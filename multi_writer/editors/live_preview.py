"""
Multi-Writer — VellumMark: Offline Markdown, LaTeX Math & Schematica Live Preview
==============================================================================
Module:       multi_writer.editors.live_preview
Layer:        Editors — VellumMark Live Preview Engine
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (os, re, html); optional `markdown`;
              `multi_writer.core.security`, `multi_writer.editors.latex_math`

Purpose:
    Renders VellumMark Markdown manuscripts with embedded LaTeX equations,
    `[@citekey]` BiblioDesk badges, and Schematica/Mermaid diagrams into
    self-contained zero-network HTML for Qt preview panes.

Security & Rootless Invariants:
    - Shields fenced code, diagrams, and math with alphanumeric sentinels
      before running `HTMLSanitizer.sanitize`, closing XSS vectors cleanly.
    - Inlines local `multi_writer/ui/assets/mermaid.min.js` for 100% air-gap
      rendering with zero external CDN requests.

Key Exports:
    - `PreviewRenderer`
"""

import os
import re
import html
import secrets
from typing import Optional, Dict, List, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..export.mermaid_renderer import MermaidRenderer

_logger = get_logger("editors.live_preview")

_PREVIEW_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_PREVIEW_HEADING_ANCHOR_RE = re.compile(r"\s*\{#([A-Za-z0-9_.:-]+)\}\s*$")
_PREVIEW_URL_CTRL_WS_RE = re.compile(r"[\x00-\x20\x7f]+")
_PREVIEW_EXT_URL_RE = re.compile(r"^(?:https?://\S|ftp://\S|mailto:\S)", re.IGNORECASE)
_PREVIEW_MD_IMAGE_RE_STR = r"!\[[^\]]*\]\((?:[^()\n]|\([^()\n]*\))+\)"
_PREVIEW_MD_LINK_RE_STR = r"(?<!\!)\[[^\]]+\]\((?:[^()\n]|\([^()\n]*\))+\)"
_PREVIEW_ANGLE_AUTOLINK_RE_STR = r"<(?:https?://|mailto:|ftp://|javascript:|data:|vbscript:)[^<>\s]+>"
_PREVIEW_BARE_URL_RE_STR = r"https?://[^\s<>\"']+"

_PREVIEW_INLINE_PROTECT_RE = re.compile(
    r"(`[^`\n]+?`|"
    + _PREVIEW_MD_IMAGE_RE_STR + r"|"
    + _PREVIEW_MD_LINK_RE_STR + r"|"
    + _PREVIEW_ANGLE_AUTOLINK_RE_STR + r"|"
    + _PREVIEW_BARE_URL_RE_STR + r")"
)


def _classify_preview_url(raw_url: str) -> Tuple[str, str]:
    """Classify a Live Preview URL into `('external', url)`, `('ftp', url)`, `('internal', '#id')`, `('relative', path)`, or `('unsafe', '')`.

    Allows ONLY `http://`, `https://`, `mailto:`, `ftp://`, `#anchor`, or safe relative paths without `:`.
    Blocks `javascript:`, `data:`, `vbscript:`, `file:`, protocol-relative `//`, and entity/control smuggling.
    """
    if raw_url is None:
        return ("unsafe", "")
    raw = str(raw_url).strip()
    if not raw or re.search(r"[\x00-\x1f\x7f]", raw):
        return ("unsafe", "")

    # Block backslashes everywhere (Windows UNC \\evil\share and mixed-slash \/evil or /\evil)
    if "\\" in raw:
        return ("unsafe", "")

    decoded = raw
    for _ in range(5):
        unesc = html.unescape(decoded)
        if unesc == decoded:
            break
        decoded = unesc

    if "\\" in decoded:
        return ("unsafe", "")

    compact = _PREVIEW_URL_CTRL_WS_RE.sub("", decoded).strip()
    if not compact or compact.startswith("//"):
        return ("unsafe", "")

    if raw.startswith("#") and compact.startswith("#"):
        if len(raw) > 1 and not re.search(r"[\s\x00-\x1f\x7f]", raw):
            return ("internal", raw)
        return ("unsafe", "")

    prefix = re.split(r"[/?#]", compact, maxsplit=1)[0]
    if ":" in prefix:
        scheme = prefix.split(":", 1)[0].lower()
        if not (_PREVIEW_EXT_URL_RE.match(raw) and _PREVIEW_EXT_URL_RE.match(compact)):
            return ("unsafe", "")
        if scheme == "ftp":
            return ("ftp", raw)
        if scheme in ("http", "https", "mailto"):
            return ("external", raw)
        return ("unsafe", "")

    raw_prefix = re.split(r"[/?#]", raw, maxsplit=1)[0]
    if ":" in raw_prefix:
        return ("unsafe", "")

    # Block local absolute filesystem paths (/etc/passwd) and parent directory traversal (../)
    path_only = re.split(r"[?#]", raw, maxsplit=1)[0]
    decoded_path = re.split(r"[?#]", decoded, maxsplit=1)[0]
    if path_only.startswith("/") or decoded_path.startswith("/"):
        return ("unsafe", "")
    path_parts = [p for p in path_only.split("/") if p]
    decoded_parts = [p for p in decoded_path.split("/") if p]
    if any(p == ".." for p in path_parts) or any(p == ".." for p in decoded_parts):
        return ("unsafe", "")
    # Also reject URL-encoded traversal (%2e%2e)
    low_path = path_only.lower()
    if "%2e%2e" in low_path or "%2f" in low_path or "%5c" in low_path:
        return ("unsafe", "")

    return ("relative", raw)


def _parse_preview_md_link(tok: str) -> Optional[Tuple[str, str]]:
    """Parse `[label](target "optional title")` or `![alt](target)` into `(label, target)`."""
    if not tok or not tok.endswith(")"):
        return None
    start = 2 if tok.startswith("![") else (1 if tok.startswith("[") else -1)
    if start < 0:
        return None
    sep_idx = tok.find("](", start)
    if sep_idx < start:
        return None
    label = tok[start:sep_idx]
    raw_dest = tok[sep_idx + 2 : -1].strip()
    if not raw_dest:
        return label, ""
    if raw_dest.startswith("<") and ">" in raw_dest:
        gt_idx = raw_dest.find(">")
        target = raw_dest[1:gt_idx].strip()
    else:
        m_title = re.match(r"^(.*?)\s+(?:\"[^\"]*\"|'[^']*')\s*$", raw_dest)
        target = m_title.group(1).strip() if m_title else raw_dest
    return label, target


def _split_preview_bare_url_punct(raw_url: str) -> Tuple[str, str]:
    """Peel trailing sentence punctuation and unbalanced closing delimiters from a bare URL."""
    url = str(raw_url or "")
    trail: List[str] = []
    while url:
        last = url[-1]
        if last in ".,;:!?'\"":
            trail.append(last)
            url = url[:-1]
            continue
        if last == ")" and url.count(")") > url.count("("):
            trail.append(last)
            url = url[:-1]
            continue
        if last == "]" and url.count("]") > url.count("["):
            trail.append(last)
            url = url[:-1]
            continue
        if last == "}" and url.count("}") > url.count("{"):
            trail.append(last)
            url = url[:-1]
            continue
        break
    return url, "".join(reversed(trail))


def _extract_preview_heading_and_id(raw_heading: str, seen_ids: set) -> Tuple[str, str]:
    """Strip optional `{#id}` from a heading and allocate a unique HTML `id` anchor."""
    s = (raw_heading or "").strip()
    m = _PREVIEW_HEADING_ANCHOR_RE.search(s)
    if m:
        visible = s[: m.start()].rstrip()
        base_id = m.group(1).strip()
    else:
        visible = s
        plain = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", visible)
        plain = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", plain)
        plain = re.sub(r"[`*_~]", "", plain)
        base_id = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or "section"

    if base_id not in seen_ids:
        seen_ids.add(base_id)
        return visible, base_id
    idx = 2
    while True:
        cand = f"{base_id}-{idx}"
        if cand not in seen_ids:
            seen_ids.add(cand)
            return visible, cand
        idx += 1


def _restore_placeholders_in_text_nodes_only(
    html_text: str,
    replacements: Dict[str, str],
    block_tokens: Optional[set] = None,
) -> str:
    """
    Restore per-render random placeholder tokens ONLY inside HTML text nodes in a
    single pass (NEVER inside tag attribute values like href/alt/title, and NEVER
    re-scanning already-restored fragments).
    """
    if not html_text or not replacements:
        return html_text

    tok_pat = re.compile("|".join(re.escape(k) for k in replacements.keys()))
    blk_set = set(block_tokens or ())

    # Unwrap standalone <p>BLOCK_TOKEN</p> ONLY when exact token occupies a <p> text node
    if blk_set:
        blk_pat = re.compile(
            r"<p>\s*(" + "|".join(re.escape(k) for k in blk_set) + r")\s*</p>"
        )
        # Split on tags vs text? Actually <p>TOKEN</p> has zero attributes and exact token body,
        # which cannot occur inside an attribute because HTMLSanitizer escapes < and > in attributes!
        html_text = blk_pat.sub(lambda m: m.group(1), html_text)

    # Split HTML into tags (<...>) vs text chunks so attribute values are NEVER touched!
    segments = re.split(r"(<[^>]+>)", html_text)
    for idx in range(0, len(segments), 2):
        seg = segments[idx]
        if seg:
            segments[idx] = tok_pat.sub(lambda m: replacements[m.group(0)], seg)
    return "".join(segments)


class PreviewRenderer:
    """Renders Markdown + LaTeX Math + Citations + Mermaid into self-contained HTML."""

    @classmethod
    def render(cls, markdown_text: str, title: str = "Preview",
               references: Optional[Dict[str, str]] = None,
               dark_mode: Optional[bool] = None,
               theme_mode: Optional[str] = None) -> str:
        md = (markdown_text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")

        # Per-render cryptographic nonce eliminates predictable placeholder injection & attribute breakout
        nonce = secrets.token_hex(12).upper()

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
            return f"\n\nMWPH{nonce}MERMAID{idx}TOKEN\n\n"
        md = re.sub(r'```mermaid[ \t]*\n(.*?)\n[ \t]*```', save_mermaid, md, flags=re.DOTALL)

        # 2. Protect non-mermaid fenced code blocks before math & section-break extraction
        code_blocks = []
        def save_code_block(match):
            idx = len(code_blocks)
            lang = match.group(1).strip()
            code_body = match.group(2)
            code_blocks.append((lang, code_body))
            return f"\n\nMWPH{nonce}CODE{idx}TOKEN\n\n"
        md = re.sub(r'```([^\n]*)\n(.*?)\n```', save_code_block, md, flags=re.DOTALL)

        # 2b. Protect mid-document Portrait <-> Landscape section break markers before HTMLSanitizer
        section_breaks = []
        def save_section_break(match):
            idx = len(section_breaks)
            section_breaks.append(match.group(1).strip().lower())
            return f"\n\nMWPH{nonce}SECBREAK{idx}TOKEN\n\n"
        md = re.sub(
            r'<!--\s*section\s*:\s*(landscape|portrait)\s*-->',
            save_section_break,
            md,
            flags=re.IGNORECASE,
        )

        # 3. Protect & extract LaTeX math (environments, display math, inline math)
        from .latex_math import LaTeXMathRenderer
        md, math_entries = LaTeXMathRenderer.extract_math_blocks(md)

        # Replace HTML comment markers with per-render random alphanumeric tokens
        for i, entry in enumerate(math_entries):
            if entry["is_display"]:
                md = md.replace(f"<!--MW_MATH_BLOCK_{i}-->", f"MWPH{nonce}MATHBLOCK{i}TOKEN")
            else:
                md = md.replace(f"<!--MW_MATH_INLINE_{i}-->", f"MWPH{nonce}MATHINLINE{i}TOKEN")

        # 4. Convert Markdown to HTML and sanitize (preserving validated ftp:// links cleanly)
        ftp_links_store: List[str] = []
        ftp_prefix = f"MWPH{nonce}FTPLINK"
        html_body = cls._markdown_to_html(md, ftp_links_store=ftp_links_store, ftp_prefix=ftp_prefix)
        from ..core.security import HTMLSanitizer
        html_body = HTMLSanitizer.sanitize(html_body)
        html_body = cls._postprocess_links_and_headings(
            html_body, ftp_links_store=ftp_links_store, ftp_prefix=ftp_prefix
        )

        # 5-7. Build unified single-pass replacement table so restored HTML is never re-scanned
        #      and tag attributes (href, alt, title) can NEVER be broken out of!
        replacements: Dict[str, str] = {}
        block_tokens: set = set()

        for i, (lang, code_body) in enumerate(code_blocks):
            clean_lang = re.sub(r'[^a-zA-Z0-9_\-+]', '', lang)
            cls_attr = f' class="language-{clean_lang}"' if clean_lang else ''
            tok = f"MWPH{nonce}CODE{i}TOKEN"
            replacements[tok] = f'<pre><code{cls_attr}>{html.escape(code_body)}</code></pre>'
            block_tokens.add(tok)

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
            tok = f"MWPH{nonce}MERMAID{i}TOKEN"
            replacements[tok] = tag
            block_tokens.add(tok)

        for i, orientation in enumerate(section_breaks):
            if orientation == "landscape":
                label = "── Section Break: Landscape Page ──"
                cls_mod = "section-break-landscape"
            else:
                label = "── Section Break: Portrait Page ──"
                cls_mod = "section-break-portrait"
            tok = f"MWPH{nonce}SECBREAK{i}TOKEN"
            replacements[tok] = (
                f'<div class="section-break-badge {cls_mod}" '
                f'data-section-orientation="{html.escape(orientation, quote=True)}">'
                f'{html.escape(label)}</div>'
            )
            block_tokens.add(tok)

        for i, entry in enumerate(math_entries):
            rendered_tag = LaTeXMathRenderer.render_to_html(entry)
            tok = f"MWPH{nonce}MATHBLOCK{i}TOKEN" if entry["is_display"] else f"MWPH{nonce}MATHINLINE{i}TOKEN"
            replacements[tok] = rendered_tag
            if entry["is_display"]:
                block_tokens.add(tok)

        html_body = _restore_placeholders_in_text_nodes_only(
            html_body, replacements, block_tokens=block_tokens
        )

        # 8. Render citations: [@citekey] strictly in plain text nodes (never inside tags/attributes/code/svg)
        def cite_replace(match):
            key = match.group(1)
            ref_info = references.get(key, "") if references else ""
            title_attr = f' title="{html.escape(ref_info, quote=True)}"' if ref_info else ""
            return f'<span class="citation-badge"{title_attr}>[@{html.escape(key)}]</span>'

        segments = re.split(
            r'(<svg\b[^>]*>.*?</svg>|<template\b[^>]*>.*?</template>|<pre\b[^>]*>.*?</pre>|<code\b[^>]*>.*?</code>|<[^>]+>)',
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
    def _postprocess_links_and_headings(
        cls,
        html_body: str,
        ftp_links_store: Optional[List[str]] = None,
        ftp_prefix: str = "MWPLACEHOLDERFTPLINK",
    ) -> str:
        """Harden links, ensure heading `id` anchors, autolink bare URLs safely, and restore validated `ftp://` anchors."""
        if not html_body:
            return ""

        # 1. Strip href-less <a>...</a> remnants (left if HTMLSanitizer stripped an unsafe href) down to plain text
        out = re.sub(
            r"<a(?![^>]*\bhref\s*=)[^>]*>(.*?)</a>",
            r"\1",
            html_body,
            flags=re.DOTALL | re.IGNORECASE,
        )

        # 2. Enforce target="_blank" rel="noopener noreferrer" on external <a href="..."> links and drop any unsafe href
        def _harden_anchor_elem(match: re.Match) -> str:
            attrs = match.group(1) or ""
            inner = match.group(2) or ""
            m_href = re.search(r'\bhref\s*=\s*"([^"]*)"', attrs, re.IGNORECASE)
            if not m_href:
                return inner
            raw_href = html.unescape(m_href.group(1))
            kind, _ = _classify_preview_url(raw_href)
            if kind == "unsafe":
                return inner
            if kind in ("external", "ftp"):
                clean_attrs = re.sub(r'\s*\b(?:target|rel)\s*=\s*"[^"]*"', "", attrs, flags=re.IGNORECASE)
                return f'<a{clean_attrs} target="_blank" rel="noopener noreferrer">{inner}</a>'
            return match.group(0)

        out = re.sub(
            r"<a\b([^>]*)>(.*?)</a>",
            _harden_anchor_elem,
            out,
            flags=re.DOTALL | re.IGNORECASE,
        )

        # 2b. Enforce _classify_preview_url on EVERY <img src="..."> (blocks ../traversal, /etc/passwd, UNC, bad schemes)
        def _harden_img_elem(match: re.Match) -> str:
            attrs = match.group(1) or ""
            m_src = re.search(r'\bsrc\s*=\s*"([^"]*)"', attrs, re.IGNORECASE)
            if not m_src:
                return ""
            raw_src = html.unescape(m_src.group(1))
            kind, _ = _classify_preview_url(raw_src)
            if kind in ("external", "relative"):
                return match.group(0)
            m_alt = re.search(r'\balt\s*=\s*"([^"]*)"', attrs, re.IGNORECASE)
            return m_alt.group(1) if m_alt else ""

        out = re.sub(
            r"<img\b([^>]*)/?>",
            _harden_img_elem,
            out,
            flags=re.DOTALL | re.IGNORECASE,
        )

        # 3. Guarantee every <h1>-<h6> carries an id="..." anchor and strips any trailing {#custom-id}
        seen_ids: set = set()
        for m_existing in re.finditer(r'<h[1-6]\b[^>]*\bid="([^"]+)"', out, re.IGNORECASE):
            seen_ids.add(m_existing.group(1))

        def _ensure_heading_id(match: re.Match) -> str:
            lvl = match.group(1)
            attrs = match.group(2) or ""
            inner = match.group(3) or ""
            m_cid = _PREVIEW_HEADING_ANCHOR_RE.search(inner)
            if m_cid:
                custom_id = m_cid.group(1).strip()
                inner = inner[: m_cid.start()].rstrip()
                seen_ids.add(custom_id)
                attrs_wo_id = re.sub(r'\s*\bid="[^"]*"', "", attrs, flags=re.IGNORECASE)
                return f'<h{lvl}{attrs_wo_id} id="{html.escape(custom_id, quote=True)}">{inner}</h{lvl}>'
            if re.search(r'\bid="[^"]+"', attrs, re.IGNORECASE):
                return match.group(0)
            plain_h = re.sub(r"<[^>]+>", "", html.unescape(inner))
            base_slug = re.sub(r"[^a-z0-9]+", "-", plain_h.lower()).strip("-") or "section"
            hid = base_slug
            idx = 2
            while hid in seen_ids:
                hid = f"{base_slug}-{idx}"
                idx += 1
            seen_ids.add(hid)
            return f'<h{lvl}{attrs} id="{html.escape(hid, quote=True)}">{inner}</h{lvl}>'

        out = re.sub(
            r"<h([1-6])\b([^>]*)>(.*?)</h\1>",
            _ensure_heading_id,
            out,
            flags=re.DOTALL | re.IGNORECASE,
        )

        # 4. Autolink bare http(s):// URLs strictly in plain text nodes (never inside <a>, <code>, <pre>, or HTML tags)
        bare_html_url_re = re.compile(
            r"https?://(?:(?!&(?:quot|lt|gt|#x27|#39);)[^\s<>\"'])+",
            re.IGNORECASE,
        )

        def _autolink_text_chunk(chunk: str) -> str:
            def _repl_url(um: re.Match) -> str:
                raw_u = html.unescape(um.group(0))
                url_core, trail = _split_preview_bare_url_punct(raw_u)
                kind, norm_u = _classify_preview_url(url_core)
                if kind == "external":
                    esc_href = html.escape(norm_u, quote=True)
                    esc_disp = html.escape(norm_u, quote=False)
                    esc_trail = html.escape(trail, quote=False)
                    return f'<a href="{esc_href}" target="_blank" rel="noopener noreferrer">{esc_disp}</a>{esc_trail}'
                return um.group(0)

            return bare_html_url_re.sub(_repl_url, chunk)

        segments = re.split(
            r"(<a\b[^>]*>.*?</a>|<code\b[^>]*>.*?</code>|<pre\b[^>]*>.*?</pre>|<[^>]+>)",
            out,
            flags=re.DOTALL | re.IGNORECASE,
        )
        for idx in range(0, len(segments), 2):
            if "http://" in segments[idx].lower() or "https://" in segments[idx].lower():
                segments[idx] = _autolink_text_chunk(segments[idx])
        out = "".join(segments)

        # 5. Restore pre-validated safe ftp:// anchors strictly inside text nodes (never tag attributes!)
        if ftp_links_store:
            ftp_map = {f"{ftp_prefix}{i}TOKEN": anchor_html for i, anchor_html in enumerate(ftp_links_store)}
            out = _restore_placeholders_in_text_nodes_only(out, ftp_map)

        return out

    @classmethod
    def _markdown_to_html(
        cls,
        text: str,
        ftp_links_store: Optional[List[str]] = None,
        ftp_prefix: str = "MWPLACEHOLDERFTPLINK",
    ) -> str:
        # Check if markdown package is available
        try:
            import markdown

            md_in = text
            if ftp_links_store is not None and "ftp://" in md_in.lower():
                def _stash_ftp(match: re.Match) -> str:
                    tok = match.group(0)
                    if tok.startswith("`"):
                        return tok
                    if tok.startswith("["):
                        parsed = _parse_preview_md_link(tok)
                        if parsed is not None:
                            kind, norm_u = _classify_preview_url(parsed[1])
                            if kind == "ftp":
                                idx_f = len(ftp_links_store)
                                lbl_html = cls._format_link_label(parsed[0])
                                ftp_links_store.append(
                                    f'<a href="{html.escape(norm_u, quote=True)}" target="_blank" rel="noopener noreferrer">{lbl_html}</a>'
                                )
                                return f"{ftp_prefix}{idx_f}TOKEN"
                    elif tok.startswith("<") and tok.endswith(">"):
                        kind, norm_u = _classify_preview_url(tok[1:-1].strip())
                        if kind == "ftp":
                            idx_f = len(ftp_links_store)
                            esc_u = html.escape(norm_u, quote=True)
                            ftp_links_store.append(
                                f'<a href="{esc_u}" target="_blank" rel="noopener noreferrer">{html.escape(norm_u, quote=False)}</a>'
                            )
                            return f"{ftp_prefix}{idx_f}TOKEN"
                    return tok

                md_in = re.sub(
                    r"`[^`\n]+?`|" + _PREVIEW_MD_LINK_RE_STR + r"|<ftp://[^<>\s]+>",
                    _stash_ftp,
                    md_in,
                    flags=re.IGNORECASE,
                )
            return markdown.markdown(md_in, extensions=['tables', 'fenced_code'])
        except Exception as exc:
            log_suppressed(_logger, "Optional python-markdown unavailable; using pure-Python fallback", exc)

        # Robust pure-Python fallback markdown converter
        lines = text.split("\n")
        out = []
        in_code = False
        in_list = False
        in_table = False
        table_has_header = False
        seen_heading_ids: set = set()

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
                    row_html = "".join(
                        f"<th>{cls._format_inline(c, ftp_links_store=ftp_links_store, ftp_prefix=ftp_prefix)}</th>"
                        for c in cells
                    )
                    out.append(f"<table><thead><tr>{row_html}</tr></thead><tbody>")
                else:
                    row_html = "".join(
                        f"<td>{cls._format_inline(c, ftp_links_store=ftp_links_store, ftp_prefix=ftp_prefix)}</td>"
                        for c in cells
                    )
                    out.append(f"<tr>{row_html}</tr>")
                continue
            else:
                close_table()

            if stripped.startswith("- ") or stripped.startswith("* "):
                if not in_list:
                    out.append("<ul>")
                    in_list = True
                item = cls._format_inline(stripped[2:], ftp_links_store=ftp_links_store, ftp_prefix=ftp_prefix)
                out.append(f"<li>{item}</li>")
                continue
            elif in_list:
                out.append("</ul>")
                in_list = False

            h_match = _PREVIEW_HEADING_RE.match(stripped)
            if h_match:
                h_lvl = min(6, max(1, len(h_match.group(1))))
                vis_h, hid = _extract_preview_heading_and_id(h_match.group(2), seen_heading_ids)
                out.append(
                    f'<h{h_lvl} id="{html.escape(hid, quote=True)}">'
                    f'{cls._format_inline(vis_h, ftp_links_store=ftp_links_store, ftp_prefix=ftp_prefix)}</h{h_lvl}>'
                )
            elif stripped.startswith("> "):
                out.append(
                    f"<blockquote>{cls._format_inline(stripped[2:], ftp_links_store=ftp_links_store, ftp_prefix=ftp_prefix)}</blockquote>"
                )
            else:
                out.append(f"<p>{cls._format_inline(stripped, ftp_links_store=ftp_links_store, ftp_prefix=ftp_prefix)}</p>")

        close_table()
        if in_list:
            out.append("</ul>")
        if in_code:
            out.append("</code></pre>")

        return "\n".join(out)

    @staticmethod
    def _format_link_label(label: str) -> str:
        """Safely HTML-escape and format inline styling inside a link label without nested links."""
        code_slots: List[str] = []

        def _stash_code(m: re.Match) -> str:
            idx = len(code_slots)
            code_slots.append(f"<code>{html.escape(m.group(1), quote=False)}</code>")
            return f"MWLBLCODE{idx}END"

        work = re.sub(r"`([^`\n]+)`", _stash_code, label or "")
        t = html.escape(work, quote=False)
        t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
        t = re.sub(r"\*(.+?)\*", r"<em>\1</em>", t)
        t = re.sub(r"~~(.+?)~~", r"<del>\1</del>", t)
        for idx, c_html in enumerate(code_slots):
            t = t.replace(f"MWLBLCODE{idx}END", c_html)
        return t

    @classmethod
    def _format_inline(
        cls,
        text: str,
        ftp_links_store: Optional[List[str]] = None,
        ftp_prefix: str = "MWPLACEHOLDERFTPLINK",
    ) -> str:
        """Format inline Markdown with strict XSS-safe URL validation, autolinks, and code protection."""
        protected: List[str] = []
        inline_nonce = secrets.token_hex(8).upper()

        def _stash(html_fragment: str) -> str:
            idx = len(protected)
            protected.append(html_fragment)
            return f"MWINL{inline_nonce}{idx}END"

        def _make_anchor(label_html: str, raw_url: str) -> str:
            kind, norm_u = _classify_preview_url(raw_url)
            if kind == "external":
                esc_href = html.escape(norm_u, quote=True)
                return f'<a href="{esc_href}" target="_blank" rel="noopener noreferrer">{label_html}</a>'
            if kind == "ftp":
                esc_href = html.escape(norm_u, quote=True)
                tag = f'<a href="{esc_href}" target="_blank" rel="noopener noreferrer">{label_html}</a>'
                if ftp_links_store is not None:
                    idx_f = len(ftp_links_store)
                    ftp_links_store.append(tag)
                    return f"{ftp_prefix}{idx_f}TOKEN"
                return tag
            if kind in ("internal", "relative"):
                esc_href = html.escape(norm_u, quote=True)
                return f'<a href="{esc_href}">{label_html}</a>'
            return label_html

        def _replace_protected(match: re.Match) -> str:
            tok = match.group(0)
            if tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
                return _stash(f"<code>{html.escape(tok[1:-1], quote=False)}</code>")
            if tok.startswith("!["):
                parsed = _parse_preview_md_link(tok)
                if parsed is not None:
                    alt_txt, src_url = parsed
                    kind, norm_src = _classify_preview_url(src_url)
                    if kind in ("external", "relative"):
                        return _stash(
                            f'<img src="{html.escape(norm_src, quote=True)}" alt="{html.escape(alt_txt, quote=True)}" />'
                        )
                    return _stash(html.escape(alt_txt, quote=False))
                return _stash(html.escape(tok, quote=False))
            if tok.startswith("["):
                parsed = _parse_preview_md_link(tok)
                if parsed is not None:
                    lbl_txt, dest_url = parsed
                    lbl_html = cls._format_link_label(lbl_txt)
                    return _stash(_make_anchor(lbl_html, dest_url))
                return _stash(html.escape(tok, quote=False))
            if tok.startswith("<") and tok.endswith(">"):
                inner_u = tok[1:-1].strip()
                kind, norm_u = _classify_preview_url(inner_u)
                if kind in ("external", "ftp"):
                    disp_txt = norm_u[7:] if norm_u.lower().startswith("mailto:") else norm_u
                    return _stash(_make_anchor(html.escape(disp_txt, quote=False), norm_u))
                return _stash(html.escape(inner_u, quote=False))
            if tok.lower().startswith(("http://", "https://")):
                url_core, trail = _split_preview_bare_url_punct(tok)
                anchor_html = _make_anchor(html.escape(url_core, quote=False), url_core)
                return _stash(anchor_html + html.escape(trail, quote=False))
            return _stash(html.escape(tok, quote=False))

        staged = _PREVIEW_INLINE_PROTECT_RE.sub(_replace_protected, text or "")
        t = html.escape(staged, quote=False)
        # Bold
        t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)
        # Italic
        t = re.sub(r'\*(.+?)\*', r'<em>\1</em>', t)
        # Strikethrough
        t = re.sub(r'~~(.+?)~~', r'<del>\1</del>', t)
        # Restore protected inline code, images, links, and autolinks
        for idx, frag in enumerate(protected):
            t = t.replace(f"MWINL{inline_nonce}{idx}END", frag)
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
