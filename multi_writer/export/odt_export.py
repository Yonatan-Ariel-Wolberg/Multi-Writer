"""
Multi-Writer — Folio Canvas: Native OASIS ODF 1.2 (`.odt`) Exporter & Importer
==============================================================================
Module:       multi_writer.export.odt_export
Layer:        Exporters — Folio Canvas (`.odt` Compatibility)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`zipfile`, `xml.etree.ElementTree`, `io`,
              `os`, `re`, `html`, `datetime`, `posixpath`, `tempfile`);
              optional Pillow / `MermaidRenderer`

Purpose:
    Provides 100% offline, pure-Python OASIS OpenDocument Text 1.2 (`.odt`)
    export and import (`OdtExporter`) supporting Portrait <-> Landscape
    section transitions, styled tables, embedded figures, and lossless
    Markdown round-tripping with zero external suites required.

Security & Rootless Invariants:
    - Writes `mimetype` first uncompressed (`ZIP_STORED`), commits archives
      atomically via `atomic_write_bytes`, enforces symlink-aware LFI
      containment on embedded images, and blocks Zip-Slip / streaming
      Zip-Bombs during `.odt` import.

Key Exports:
    - `OdtExporter`
"""

from __future__ import annotations

import datetime
import html
import io
import logging
import os
import posixpath
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from typing import Any, Dict, List, Optional, Tuple

from ..core.recovery import atomic_write_bytes

try:
    from ..core.logging_utils import get_logger, log_suppressed

    _logger = get_logger("multi_writer.export.odt_export")
except Exception:
    _logger = logging.getLogger("multi_writer.export.odt_export")

    def log_suppressed(logger, context, exc, *, level=logging.DEBUG):
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)


ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"

# OASIS ODF 1.2 XML Namespace URIs
OFFICE_NS = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
STYLE_NS = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
TABLE_NS = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
DRAW_NS = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
FO_NS = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
XLINK_NS = "http://www.w3.org/1999/xlink"
DC_NS = "http://purl.org/dc/elements/1.1/"
META_NS = "urn:oasis:names:tc:opendocument:xmlns:meta:1.0"
SVG_NS = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
MANIFEST_NS = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"

_INVALID_XML_CTRL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]"
)
_MAX_ODT_IMAGE_BYTES = 50 * 1024 * 1024
_XML_XXE_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_XXE_TEXT_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_ODT_SVG_DOCTYPE_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b[^>]*>", re.IGNORECASE | re.DOTALL)


def _assert_no_xml_xxe(xml_bytes: bytes, member_name: str = "XML") -> None:
    """Fail-closed guard blocking XML <!DOCTYPE / <!ENTITY (XXE & Billion-Laughs) declarations across all encodings."""
    if not xml_bytes:
        return
    if _XML_XXE_RE.search(xml_bytes):
        raise ValueError(
            f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in ODT member {member_name!r}."
        )
    if b"\x00" in xml_bytes:
        if _XML_XXE_RE.search(xml_bytes.replace(b"\x00", b"")):
            raise ValueError(
                f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in ODT member {member_name!r}."
            )
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        decoded = xml_bytes.decode(enc, errors="replace")
        if _XML_XXE_TEXT_RE.search(decoded):
            raise ValueError(
                f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in ODT member {member_name!r}."
            )
        if enc.startswith("utf-16") and len(xml_bytes) > 1:
            if _XML_XXE_TEXT_RE.search(xml_bytes[1:].decode(enc, errors="replace")):
                raise ValueError(
                    f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in ODT member {member_name!r}."
                )


_ODT_CSS_HEX_ESCAPE_RE = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?")
_ODT_CSS_CHAR_ESCAPE_RE = re.compile(r"\\([^\r\n\f0-9a-fA-F])")
_ODT_CSS_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_ODT_DANGEROUS_CSS_RE = re.compile(
    r"(?:@import\b|javascript\s*:|vbscript\s*:|data\s*:\s*text/html|data\s*:\s*image/svg\+xml|"
    r"expression\s*\(|behavior\s*:|-moz-binding\s*:|"
    r"(?<![A-Za-z0-9_-])(?:-(?:webkit|moz|o|ms)-)?(?:src|image|image-set|cross-fade|element)\s*\(|"
    r"url\s*\(\s*(?:['\"]\s*(?![\s#])|(?![\s'\"#])))",
    re.IGNORECASE,
)
_ODT_SVG_ALLOWED_NS = "http://www.w3.org/2000/svg"
_ODT_SVG_BLOCKED_ATTRS = frozenset({
    "srcset", "poster", "ping", "codebase", "archive",
    "longdesc", "usemap", "dynsrc", "lowsrc",
    "base", "manifest", "profile", "background",
})
_ODT_SVG_PRESENTATION_URL_ATTRS = frozenset({
    "filter", "fill", "stroke", "clip-path", "mask", "mask-image",
    "marker", "marker-start", "marker-mid", "marker-end",
    "cursor", "shape-inside", "shape-subtract", "offset-path",
    "background", "background-image", "list-style", "list-style-image",
    "border-image", "border-image-source", "content",
})
_ODT_SVG_ATTR_URL_FUNC_HINT_RE = re.compile(
    r"(?:url|src|image|image-set|cross-fade|element|expression)\s*\(|"
    r"(?:javascript|vbscript)\s*:|"
    r"data\s*:\s*(?:text/html|image/svg\+xml)",
    re.IGNORECASE,
)
_ODT_SVG_SAFE_RASTER_DATA_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)
_ODT_SVG_STYLE_EXT_URL_RE = _ODT_DANGEROUS_CSS_RE


def _strip_odt_css_comments_linear(css: str) -> str:
    """Strictly O(N) CSS ``/* ... */`` comment stripper (truncates trailing unclosed ``/*`` immediately)."""
    if "/*" not in css:
        return css
    out: List[str] = []
    pos = 0
    n = len(css)
    while pos < n:
        start = css.find("/*", pos)
        if start == -1:
            out.append(css[pos:])
            break
        out.append(css[pos:start])
        end = css.find("*/", start + 2)
        if end == -1:
            break
        pos = end + 2
    return "".join(out)


def _normalize_odt_css(css: str) -> str:
    """Strip CSS comments in O(N) time and decode backslash/hex escapes to defeat obfuscation."""
    s = str(css or "")
    for _ in range(4):
        prev = s
        s = _strip_odt_css_comments_linear(s)

        def _dec_hex(m: re.Match) -> str:
            cp = int(m.group(1), 16)
            if cp == 0 or cp > 0x10FFFF or (0xD800 <= cp <= 0xDFFF):
                return "\ufffd"
            return chr(cp)

        s = _ODT_CSS_HEX_ESCAPE_RE.sub(_dec_hex, s)
        s = _ODT_CSS_CHAR_ESCAPE_RE.sub(r"\1", s)
        s = _INVALID_XML_CTRL_RE.sub("", s)
        if s == prev:
            break
    return s


def _sanitize_odt_css_inline(style_val: str) -> str:
    norm = _normalize_odt_css(style_val)
    if not norm.strip():
        return ""
    safe_decls = [d.strip() for d in norm.split(";") if d.strip() and not _ODT_DANGEROUS_CSS_RE.search(d)]
    joined = "; ".join(safe_decls)
    return "" if _ODT_DANGEROUS_CSS_RE.search(joined) else joined


def _sanitize_odt_css_stylesheet(css_text: str) -> str:
    norm = _normalize_odt_css(css_text)
    if not norm.strip() or "{" not in norm or "}" not in norm:
        return ""
    norm = re.sub(r"@import\b[^;\n]*(?:;|$)", "", norm, flags=re.IGNORECASE)
    out_rules: List[str] = []
    pos = 0
    n = len(norm)
    while pos < n:
        open_b = norm.find("{", pos)
        if open_b == -1:
            break
        close_b = norm.find("}", open_b + 1)
        if close_b == -1:
            break
        inner_open = norm.rfind("{", open_b + 1, close_b)
        if inner_open != -1:
            sel_start = norm.rfind("{", pos, inner_open) + 1
            open_b = inner_open
        else:
            sel_start = pos
        sel_raw = norm[sel_start:open_b]
        if "@" in sel_raw:
            sel_raw = sel_raw.rsplit("@", 1)[-1]
        sel = sel_raw.strip()
        body = norm[open_b + 1 : close_b]
        pos = close_b + 1
        if not sel or _ODT_DANGEROUS_CSS_RE.search(sel):
            continue
        safe_decls = _sanitize_odt_css_inline(body)
        if safe_decls:
            out_rules.append(f"{sel} {{{safe_decls}}}")
    result = "\n".join(out_rules).strip()
    return "" if _ODT_DANGEROUS_CSS_RE.search(result) else result
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_SECTION_ORIENT_RE = re.compile(
    r"^<!--\s*section\s*:\s*(landscape|portrait)\s*-->$",
    re.IGNORECASE,
)
_SECTION_PAGENUM_RE = re.compile(
    r"^<!--\s*[Ss][Ee][Cc][Tt][Ii][Oo][Nn]\s*:\s*[Pp][Aa][Gg][Ee]-[Nn][Uu][Mm][Bb][Ee][Rr]\s+"
    r"(roman|Roman|arabic|Arabic|alph|Alph|none|None|gobble|Gobble)"
    r"(?:\s+[Ss][Tt][Aa][Rr][Tt]\s*=\s*(\d+))?\s*-->$"
)
_SECTION_TITLEPAGE_UNNUMBERED_RE = re.compile(
    r"^<!--\s*section\s*:\s*titlepage-unnumbered\s*-->$",
    re.IGNORECASE,
)
_PAGENUM_FMT_TO_ODF: Dict[str, Optional[str]] = {
    "roman": "i",
    "Roman": "I",
    "arabic": "1",
    "alph": "a",
    "Alph": "A",
    "none": None,
    "gobble": None,
}
_ODF_TO_PAGENUM_FMT: Dict[str, str] = {
    "i": "roman",
    "I": "Roman",
    "1": "arabic",
    "a": "alph",
    "A": "Alph",
}
_DIAG_TOKEN_ODT_RE = re.compile(r"\[\[diag\s*:\s*([^|\]]+?)\s*\|\s*([^\]]+?)\s*\]\]", re.IGNORECASE)


def _normalize_odt_pagenum_fmt(raw_fmt: str) -> str:
    s = (raw_fmt or "").strip()
    if s in ("roman", "Roman", "alph", "Alph"):
        return s
    if s.lower() in ("none", "gobble"):
        return "none"
    return "arabic"


def _split_odt_pipe_row(raw_row: str) -> List[str]:
    """Split a Markdown pipe-table row safely without breaking `[[diag:Row|Col]]` or inline `` `code|pipes` ``."""
    inner = (raw_row or "").strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|") and not inner.endswith(r"\|"):
        inner = inner[:-1]
    cells: List[str] = []
    buf: List[str] = []
    i = 0
    n = len(inner)
    b_depth = 0
    c_depth = 0
    in_code = False
    while i < n:
        ch = inner[i]
        if ch == "\\" and not in_code and i + 1 < n:
            if inner[i + 1] == "|":
                buf.append("|")
            else:
                buf.append(inner[i : i + 2])
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
            i += 1
            continue
        if not in_code:
            if ch == "[":
                b_depth += 1
                buf.append(ch)
            elif ch == "]":
                b_depth = max(0, b_depth - 1)
                buf.append(ch)
            elif ch == "{":
                c_depth += 1
                buf.append(ch)
            elif ch == "}":
                c_depth = max(0, c_depth - 1)
                buf.append(ch)
            elif ch == "|" and b_depth == 0 and c_depth == 0:
                cells.append("".join(buf).strip())
                buf = []
            else:
                buf.append(ch)
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _detect_odt_image_magic(raw: bytes, ext_low: str) -> bool:
    """Validate that raw file bytes actually match the declared image extension."""
    if not raw:
        return False
    if ext_low == ".png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if ext_low in (".jpg", ".jpeg"):
        return raw.startswith(b"\xff\xd8\xff")
    if ext_low == ".gif":
        return raw.startswith((b"GIF87a", b"GIF89a"))
    if ext_low == ".bmp":
        return raw.startswith(b"BM")
    if ext_low == ".webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    if ext_low == ".svg":
        head = raw[:1024].lstrip()
        return head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in raw[:2048])
    return False


def _sanitize_odt_svg_bytes(raw: bytes) -> Optional[bytes]:
    """Strip DTD/XXE, <script>, SMIL, <ev:listener>, <foreignObject>, on* handlers, and unsafe CSS/href from SVG."""
    try:
        _assert_no_xml_xxe(raw, "embedded_svg")
        if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
            decoded = raw.decode("utf-32", errors="replace")
        elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            decoded = raw.decode("utf-16", errors="replace")
        else:
            decoded = raw.decode("utf-8", errors="replace")
        text = _INVALID_XML_CTRL_RE.sub("", decoded)
        if _XML_XXE_TEXT_RE.search(text):
            return None
        root = ET.fromstring(text.encode("utf-8"))
    except Exception as exc:
        log_suppressed(_logger, "Rejected invalid SVG asset during ODT export", exc)
        return None

    def _local(tag: str) -> str:
        s = tag.rsplit("}", 1)[-1] if "}" in tag else tag
        return s.rsplit(":", 1)[-1].lower()

    def _ns_uri(tag: str) -> str:
        if isinstance(tag, str) and tag.startswith("{"):
            end_b = tag.find("}")
            if end_b != -1:
                return tag[1:end_b].strip()
        return ""

    root_ns = _ns_uri(root.tag)
    if _local(root.tag) != "svg" or (root_ns and root_ns != _ODT_SVG_ALLOWED_NS):
        return None
    blocked = {
        "script", "foreignobject", "iframe", "object", "embed", "applet",
        "handler", "listener", "set", "animate", "animatecolor",
        "animatetransform", "animatemotion", "discard",
        "img", "source", "video", "audio", "track", "link", "meta", "base",
        "form", "input", "button", "textarea", "select", "frame", "frameset", "picture",
        "body", "html", "head", "table", "thead", "tbody", "tfoot", "tr", "td", "th",
    }

    def _clean(el: ET.Element) -> None:
        for ch in list(el):
            if not isinstance(ch.tag, str):
                el.remove(ch)
                continue
            ch_ns = _ns_uri(ch.tag)
            if ch_ns and ch_ns != _ODT_SVG_ALLOWED_NS:
                el.remove(ch)
                continue
            ltag = _local(ch.tag)
            if ltag in blocked:
                el.remove(ch)
            elif ltag == "style":
                raw_css = "".join(ch.itertext())
                for sub in list(ch):
                    ch.remove(sub)
                clean_css = _sanitize_odt_css_stylesheet(raw_css)
                if clean_css:
                    ch.text = clean_css
                else:
                    el.remove(ch)
            else:
                _clean(ch)
        el_tag = _local(el.tag)
        for ak in list(el.attrib):
            lk = _local(ak)
            val = _INVALID_XML_CTRL_RE.sub("", el.attrib[ak])
            if lk.startswith("on") or lk in _ODT_SVG_BLOCKED_ATTRS:
                del el.attrib[ak]
                continue
            if lk in ("href", "src", "action", "formaction"):
                compact = re.sub(r"[\x00-\x20\x7f]+", "", val).lower()
                allowed = False
                if lk == "href":
                    if el_tag == "a":
                        allowed = (
                            compact.startswith("#")
                            or compact.startswith("http://")
                            or compact.startswith("https://")
                        )
                    elif el_tag in ("image", "feimage"):
                        allowed = compact.startswith("#") or bool(
                            _ODT_SVG_SAFE_RASTER_DATA_RE.match(compact)
                        )
                    else:
                        # <use> and all other elements allow internal #fragment refs ONLY
                        allowed = compact.startswith("#")
                if allowed:
                    el.attrib[ak] = val
                else:
                    del el.attrib[ak]
                continue
            if lk == "style":
                clean_style = _sanitize_odt_css_inline(val)
                if clean_style:
                    el.attrib[ak] = clean_style
                else:
                    del el.attrib[ak]
                continue
            if (
                lk in _ODT_SVG_PRESENTATION_URL_ATTRS
                or "(" in val
                or "\\" in val
                or "/*" in val
                or ":" in val
            ):
                norm_val = _normalize_odt_css(val)
                if lk in _ODT_SVG_PRESENTATION_URL_ATTRS:
                    if _ODT_DANGEROUS_CSS_RE.search(norm_val):
                        del el.attrib[ak]
                        continue
                elif (
                    _ODT_SVG_ATTR_URL_FUNC_HINT_RE.search(norm_val)
                    and _ODT_DANGEROUS_CSS_RE.search(norm_val)
                ):
                    del el.attrib[ak]
                    continue
            el.attrib[ak] = val

    _clean(root)
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    return ET.tostring(root, encoding="utf-8", xml_declaration=False)


def _clean_odt_diag_cell(cell_text: str) -> str:
    s = (cell_text or "").strip()
    m = _DIAG_TOKEN_ODT_RE.search(s)
    if m:
        return (s[: m.start()] + f"{m.group(2).strip()} / {m.group(1).strip()}" + s[m.end() :]).strip()
    m_db = re.search(r"\\diagbox(?:\[[^\]]*\])?\s*\{([^{}]*)\}\s*\{([^{}]*)\}", s)
    if m_db:
        return (s[: m_db.start()] + f"{m_db.group(2).strip()} / {m_db.group(1).strip()}" + s[m_db.end() :]).strip()
    return cell_text
_MERMAID_CAPTION_COMMENT_RE = re.compile(
    r"^<!--\s*(?:caption|figure)\s*:\s*(.+?)\s*-->$",
    re.IGNORECASE,
)
_ITALIC_FIGURE_CAPTION_RE = re.compile(
    r"^[*_]\s*((?:Figure|Fig\.?)\s+[^*_]+?)\s*[*_]$",
    re.IGNORECASE,
)
_MD_IMAGE_LINE_RE = re.compile(
    r'^!\[([^\]]*)\]\(\s*(?:<([^>]+)>|([^)\s]+))(?:\s+(?:"[^"]*"|\'[^\']*\'))?\s*\)$'
)
_FOOTNOTE_DEF_RE = re.compile(r"^\[\^([a-zA-Z0-9_\-]+)\]:\s*(.*)$")
_ORDERED_LIST_RE = re.compile(r"^\d+\.\s+(.+)$")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")

_SUPPORTED_IMAGE_EXTS = frozenset({".svg", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"})
_REMOTE_URI_PREFIXES = ("http://", "https://", "ftp://", "data:", "file://", "mailto:")
_EXT_TO_MEDIA_TYPE = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
}

_ODT_HEADING_ANCHOR_RE = re.compile(r"\s*\{#([A-Za-z0-9_.:-]+)\}\s*$")
_ODT_LINK_CTRL_WS_RE = re.compile(r"[\x00-\x20\x7f]+")
_ODT_SAFE_EXT_URL_RE = re.compile(r"^(?:https?://\S|ftp://\S|mailto:\S)", re.IGNORECASE)
_ODT_MD_LINK_RE_STR = r"(?<!\!)\[[^\]]+\]\((?:[^()\n]|\([^()\n]*\))+\)"
_ODT_ANGLE_AUTOLINK_RE_STR = r"<(?:https?://|mailto:|ftp://|javascript:|data:|vbscript:)[^<>\s]+>"
_ODT_BARE_URL_RE_STR = r"https?://[^\s<>]+"

_ODT_ANGLE_AUTOLINK_RE = re.compile(_ODT_ANGLE_AUTOLINK_RE_STR)
_ODT_BARE_URL_RE = re.compile(_ODT_BARE_URL_RE_STR)
_ODT_FOOTNOTE_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")
_ODT_INLINE_TRIGGER_FULL_RE = re.compile(r"`|\{(?:\+\+|--|~~|>>)|\[|<|https?://|\*|__|~~")
_ODT_INLINE_TRIGGER_LABEL_RE = re.compile(r"`|\*|__|~~")


def _tokenize_odt_inline_linear(text: str, *, include_links_and_critic: bool = True) -> List[str]:
    """Strictly O(N) monotonic close-watermark tokenizer for inline ODT Markdown & CriticMarkup.

    Immune to ReDoS / quadratic backtracking on unclosed ``{++``, ``{~~a~>``, ``{--``, ``{>>``,
    and Markdown link ``[a](x `` repetitions while preserving exact token parity.
    """
    src = text or ""
    if not src:
        return []
    # Fast C-level pre-check: build minimal active trigger set so unclosed repeated delimiters
    # with no matching closer anywhere in `src` short-circuit in O(N) C-scan (<1 ms).
    active_alts: List[str] = []
    if "`" in src:
        first_bt = src.find("`")
        if src.find("`", first_bt + 1) != -1:
            active_alts.append("`")
    if include_links_and_critic:
        critic_openers: List[str] = []
        if "++}" in src:
            critic_openers.append(r"\+\+")
        if "--}" in src:
            critic_openers.append("--")
        if "~~}" in src and "~>" in src:
            critic_openers.append("~~")
        if "<<}" in src:
            critic_openers.append(">>")
        if critic_openers:
            active_alts.append(r"\{(?:" + "|".join(critic_openers) + r")")
        if "[" in src and "]" in src and ("[^" in src or ("](" in src and ")" in src)):
            active_alts.append(r"\[")
        if "<" in src and ">" in src:
            active_alts.append("<")
        if "http://" in src or "https://" in src:
            active_alts.append("https?://")
    if "*" in src:
        first_st = src.find("*")
        if src.find("*", first_st + 1) != -1:
            active_alts.append(r"\*")
    if "__" in src:
        first_us = src.find("__")
        if src.find("__", first_us + 2) != -1:
            active_alts.append("__")
    if "~~" in src:
        first_tl = src.find("~~")
        if src.find("~~", first_tl + 2) != -1:
            active_alts.append("~~")
    if not active_alts:
        return [src]
    trigger_re = re.compile("|".join(active_alts))
    n = len(src)
    tokens: List[str] = []
    plain_chunks: List[str] = []
    wm: Dict[str, int] = {}
    pos = 0
    line_end = -1

    def _flush_plain() -> None:
        if plain_chunks:
            tokens.append("".join(plain_chunks))
            plain_chunks.clear()

    def _next_delim(delim: str, start_pos: int) -> int:
        cached = wm.get(delim, -2)
        if cached != -1 and cached < start_pos:
            cached = src.find(delim, start_pos)
            wm[delim] = cached
        return cached

    def _ensure_line_end(idx: int) -> int:
        nonlocal line_end
        if idx >= line_end:
            nl = src.find("\n", idx)
            line_end = n if nl == -1 else nl
        return line_end

    while pos < n:
        m = trigger_re.search(src, pos)
        if not m:
            plain_chunks.append(src[pos:])
            break
        idx = m.start()
        if idx > pos:
            plain_chunks.append(src[pos:idx])
        ch = src[idx]
        matched_end = -1

        if ch == "`":
            le = _ensure_line_end(idx + 1)
            cl = _next_delim("`", idx + 1)
            if cl != -1 and cl < le and cl > idx + 1:
                matched_end = cl + 1

        elif ch == "{" and include_links_and_critic:
            le = _ensure_line_end(idx)
            three = src[idx : idx + 3]
            if three == "{++":
                cl = _next_delim("++}", idx + 3)
                if cl != -1 and cl < le:
                    matched_end = cl + 3
            elif three == "{--":
                cl = _next_delim("--}", idx + 3)
                if cl != -1 and cl < le:
                    matched_end = cl + 3
            elif three == "{~~":
                cl_end = _next_delim("~~}", idx + 3)
                if cl_end != -1 and cl_end < le:
                    arr = _next_delim("~>", idx + 3)
                    if arr != -1 and arr < cl_end:
                        cl = _next_delim("~~}", arr + 2)
                        if cl != -1 and cl < le:
                            matched_end = cl + 3
            elif three == "{>>":
                cl = _next_delim("<<}", idx + 3)
                if cl != -1 and cl < le:
                    matched_end = cl + 3

        elif ch == "[" and include_links_and_critic:
            # 1. Footnote / comment footnote: [^comment: ...] or [^id]
            if idx + 1 < n and src[idx + 1] == "^":
                rb = _next_delim("]", idx + 2)
                if rb != -1:
                    inner_fn = src[idx + 2 : rb]
                    if inner_fn.startswith("comment:") and len(inner_fn[8:].lstrip()) > 0:
                        matched_end = rb + 1
                    elif _ODT_FOOTNOTE_ID_RE.fullmatch(inner_fn):
                        matched_end = rb + 1
            # 2. Markdown link: (?<!\!)[label](dest) with 1-level balanced parens
            if matched_end == -1 and (idx == 0 or src[idx - 1] != "!"):
                rb = _next_delim("]", idx + 1)
                if rb != -1 and rb > idx + 1 and rb + 1 < n and src[rb + 1] == "(":
                    le = _ensure_line_end(rb + 2)
                    next_rp = _next_delim(")", rb + 2)
                    if next_rp != -1 and next_rp < le:
                        j = rb + 2
                        depth = 0
                        while j < le:
                            cj = src[j]
                            if cj == "(":
                                if depth == 0:
                                    depth = 1
                                else:
                                    break
                            elif cj == ")":
                                if depth == 1:
                                    depth = 0
                                else:
                                    if j > rb + 2:
                                        matched_end = j + 1
                                    break
                            j += 1

        elif ch == "<" and include_links_and_critic:
            ma = _ODT_ANGLE_AUTOLINK_RE.match(src, idx)
            if ma:
                matched_end = ma.end()

        elif ch == "h" and include_links_and_critic:
            mb = _ODT_BARE_URL_RE.match(src, idx)
            if mb:
                matched_end = mb.end()

        elif ch == "*":
            if src[idx : idx + 3] == "***":
                cl = _next_delim("***", idx + 3)
                if cl != -1 and cl > idx + 3 and _next_delim("*", idx + 3) == cl:
                    matched_end = cl + 3
            if matched_end == -1 and src[idx : idx + 2] == "**":
                cl = _next_delim("**", idx + 2)
                if cl != -1 and cl > idx + 2 and _next_delim("*", idx + 2) == cl:
                    matched_end = cl + 2
            if matched_end == -1:
                le = _ensure_line_end(idx + 1)
                cl = _next_delim("*", idx + 1)
                if cl != -1 and cl < le and cl > idx + 1:
                    matched_end = cl + 1

        elif ch == "_":
            if src[idx : idx + 2] == "__":
                le = _ensure_line_end(idx + 2)
                cl = _next_delim("__", idx + 2)
                if cl != -1 and cl < le and cl > idx + 2 and _next_delim("_", idx + 2) == cl:
                    matched_end = cl + 2

        elif ch == "~":
            if src[idx : idx + 2] == "~~":
                le = _ensure_line_end(idx + 2)
                cl = _next_delim("~~", idx + 2)
                if cl != -1 and cl < le and cl > idx + 2 and _next_delim("~", idx + 2) == cl:
                    matched_end = cl + 2

        if matched_end != -1:
            _flush_plain()
            tokens.append(src[idx:matched_end])
            pos = matched_end
        else:
            step = m.end() - idx
            plain_chunks.append(src[idx : idx + step])
            pos = idx + step

    _flush_plain()
    return tokens


def _classify_odt_link_target(raw_target: str) -> Tuple[str, str]:
    """Classify a link target into `('external', url)`, `('internal', anchor)`, or `('unsafe', '')`.

    Allows ONLY `http://`, `https://`, `mailto:`, `ftp://`, and internal `#anchor`.
    Blocks `javascript:`, `data:`, `vbscript:`, `file:`, protocol-relative `//`, and entity/control smuggling.
    """
    if raw_target is None:
        return ("unsafe", "")
    raw = str(raw_target).strip()
    if not raw or re.search(r"[\x00-\x1f\x7f]", raw):
        return ("unsafe", "")

    decoded = raw
    for _ in range(5):
        unesc = html.unescape(decoded)
        if unesc == decoded:
            break
        decoded = unesc

    compact = _ODT_LINK_CTRL_WS_RE.sub("", decoded).strip()
    if not compact or compact.startswith("//"):
        return ("unsafe", "")

    if raw.startswith("#") and compact.startswith("#"):
        anchor = _normalize_odt_anchor(raw[1:])
        if anchor and not re.search(r"[\s\x00-\x1f\x7f]", raw[1:].strip()):
            return ("internal", anchor)
        return ("unsafe", "")

    if _ODT_SAFE_EXT_URL_RE.match(raw) and _ODT_SAFE_EXT_URL_RE.match(compact):
        return ("external", raw)

    return ("unsafe", "")


def _parse_odt_md_link_token(tok: str) -> Optional[Tuple[str, str]]:
    """Parse a Markdown `[label](target "optional title")` token into `(label, target)`."""
    if not tok or not tok.startswith("[") or not tok.endswith(")"):
        return None
    sep_idx = tok.find("](")
    if sep_idx <= 0:
        return None
    label = tok[1:sep_idx]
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


def _split_odt_bare_url_trailing_punct(raw_url: str) -> Tuple[str, str]:
    """Peel sentence-ending punctuation and unbalanced closing delimiters from a bare URL."""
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


def _extract_odt_heading_and_anchor(raw_heading: str) -> Tuple[str, Optional[str]]:
    """Strip trailing `{#anchor-id}` from a Markdown heading and return `(visible_text, explicit_anchor)`."""
    s = (raw_heading or "").strip()
    m = _ODT_HEADING_ANCHOR_RE.search(s)
    if m:
        return s[: m.start()].rstrip(), m.group(1).strip()
    return s, None


def _slugify_odt_heading(text: str) -> str:
    """Compute a clean lowercase ASCII slug from heading text."""
    s = str(text or "")
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[`*_~]", "", s)
    slug = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return slug or "section"


def _normalize_odt_anchor(raw_anchor: str) -> str:
    """Normalize an explicit `{#id}` or `#anchor` target into a clean ODF bookmark name."""
    raw = (raw_anchor or "").strip().lstrip("#").lower()
    cleaned = re.sub(r"[^a-z0-9_.:-]+", "-", raw).strip("-")
    return cleaned or "section"


def _alloc_odt_bookmark(raw_anchor: str, seen: set) -> str:
    """Allocate a unique ODF `<text:bookmark text:name="..."/>` identifier within the document."""
    base = _normalize_odt_anchor(raw_anchor)
    if base not in seen:
        seen.add(base)
        return base
    idx = 2
    while True:
        cand = f"{base}-{idx}"
        if cand not in seen:
            seen.add(cand)
            return cand
        idx += 1


def _xml_clean(text: str) -> str:
    """Strip XML 1.0 illegal control characters and XML-escape text safely."""
    return html.escape(_INVALID_XML_CTRL_RE.sub("", str(text or "")), quote=True)


def _encode_odf_text(text: str) -> str:
    """Encode plain text into ODF XML preserving runs of multiple spaces and tabs."""
    cleaned = _INVALID_XML_CTRL_RE.sub("", str(text or ""))
    if not cleaned:
        return ""
    out: List[str] = []
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch == "\t":
            out.append("<text:tab/>")
            i += 1
        elif ch == "\n":
            out.append("<text:line-break/>")
            i += 1
        elif ch == " ":
            j = i
            while j < n and cleaned[j] == " ":
                j += 1
            count = j - i
            if count == 1 and i > 0 and j < n:
                out.append(" ")
            elif count == 1:
                out.append("<text:s/>")
            else:
                out.append(f'<text:s text:c="{count}"/>')
            i = j
        else:
            j = i
            while j < n and cleaned[j] not in (" ", "\t", "\n"):
                j += 1
            out.append(html.escape(cleaned[i:j], quote=False))
            i = j
    return "".join(out)


def _is_within_root(candidate_path: str, root_dir: str) -> bool:
    """Return True iff `candidate_path` resolves (following symlinks) inside `root_dir`."""
    if not candidate_path or not root_dir or "\x00" in candidate_path:
        return False
    try:
        real_root = os.path.realpath(os.path.abspath(root_dir))
        real_cand = os.path.realpath(os.path.abspath(candidate_path))
        return os.path.commonpath([real_root, real_cand]) == real_root
    except (ValueError, OSError) as exc:
        log_suppressed(_logger, f"ODT path containment check failed for {candidate_path!r}", exc)
        return False


def _fit_odt_image_cm(
    img_path: str,
    max_w_cm: float = 15.5,
    max_h_cm: float = 18.0,
) -> Tuple[float, float]:
    """Compute aspect-preserving `(width_cm, height_cm)` fitting inside ODF page margins."""
    try:
        from PIL import Image

        with Image.open(img_path) as im:
            w_px, h_px = im.size
            if w_px > 0 and h_px > 0:
                aspect = h_px / float(w_px)
                target_w = max_w_cm
                target_h = target_w * aspect
                if target_h > max_h_cm:
                    target_h = max_h_cm
                    target_w = target_h / aspect
                return max(1.5, round(target_w, 3)), max(1.0, round(target_h, 3))
    except Exception as exc:
        log_suppressed(_logger, f"Could not inspect raster image dimensions for {img_path!r}", exc)

    # Fallback: check SVG viewBox/width/height attributes if SVG file
    if img_path and img_path.lower().endswith(".svg") and os.path.isfile(img_path):
        svg_raw = b""
        try:
            with open(img_path, "rb") as _svg_fh:
                svg_raw = _svg_fh.read(_MAX_ODT_IMAGE_BYTES + 1)
        except OSError as exc:
            log_suppressed(_logger, f"Could not read SVG file {img_path!r}", exc)
            svg_raw = b""
        if svg_raw and len(svg_raw) <= _MAX_ODT_IMAGE_BYTES:
            _assert_no_xml_xxe(svg_raw, img_path)
            try:
                root = ET.fromstring(svg_raw)
                vb = (root.get("viewBox") or "").strip()
                w_val, h_val = 0.0, 0.0
                if vb:
                    parts = [p for p in re.split(r"[\s,]+", vb) if p]
                    if len(parts) == 4:
                        w_val = float(parts[2])
                        h_val = float(parts[3])
                if w_val <= 0 or h_val <= 0:
                    m_w = re.match(r"^\s*([0-9.]+)", root.get("width") or "")
                    m_h = re.match(r"^\s*([0-9.]+)", root.get("height") or "")
                    if m_w and m_h:
                        w_val, h_val = float(m_w.group(1)), float(m_h.group(1))
                if w_val > 0 and h_val > 0:
                    aspect = h_val / w_val
                    target_w = max_w_cm
                    target_h = target_w * aspect
                    if target_h > max_h_cm:
                        target_h = max_h_cm
                        target_w = target_h / aspect
                    return max(1.5, round(target_w, 3)), max(1.0, round(target_h, 3))
            except Exception as exc:
                log_suppressed(_logger, f"Could not inspect SVG viewBox for {img_path!r}", exc)

    return round(max_w_cm, 3), round(max_w_cm * 0.6, 3)


def _parse_dimension_mm(raw: str) -> float:
    """Parse ODF length strings (`210mm`, `21cm`, `8.5in`, `595pt`) into millimetres."""
    s = (raw or "").strip().lower()
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*(mm|cm|in|pt)?$", s)
    if not m:
        return 0.0
    val = float(m.group(1))
    unit = m.group(2) or "mm"
    if unit == "cm":
        return val * 10.0
    if unit == "in":
        return val * 25.4
    if unit == "pt":
        return val * 25.4 / 72.0
    return val


def _extract_mermaid_caption(
    mermaid_code: str,
    fig_num: int,
    explicit_caption: Optional[str] = None,
) -> str:
    if explicit_caption and explicit_caption.strip():
        return explicit_caption.strip()
    for raw_ln in (mermaid_code or "").splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        m_acc = re.match(r"^accTitle\s*:\s*(.+)$", ln, re.IGNORECASE)
        if m_acc and m_acc.group(1).strip():
            return f"Figure {fig_num}: {m_acc.group(1).strip()}"
        m_cmt = re.match(r"^%%\s*(?:title|caption)\s*:\s*(.+)$", ln, re.IGNORECASE)
        if m_cmt and m_cmt.group(1).strip():
            return f"Figure {fig_num}: {m_cmt.group(1).strip()}"
        m_pie = re.match(r"^pie\b.*?\btitle\s+(.+)$", ln, re.IGNORECASE)
        if m_pie and m_pie.group(1).strip():
            return f"Figure {fig_num}: {m_pie.group(1).strip()}"
    return f"Figure {fig_num}: Mermaid diagram"


def _parse_critic_comment_payload(inner: str, default_author: str = "Reviewer") -> Tuple[str, str]:
    """Parse `{>>Author: comment text<<}` or `{>>comment text<<}` into `(author, comment_text)`."""
    cleaned = (inner or "").strip()
    m = re.match(r"^([^:\n]{1,60}):\s*(.+)$", cleaned, re.DOTALL)
    if m:
        cand_author = m.group(1).strip()
        cand_text = m.group(2).strip()
        if cand_author and cand_text and not cand_author.lower().startswith(("http", "https", "ftp")):
            return cand_author, cand_text
    return (default_author or "Reviewer").strip() or "Reviewer", cleaned


class OdtExporter:
    """Pure-Python OASIS OpenDocument Text 1.2 (`.odt`) exporter and importer."""

    MAX_ODT_FILES = 2_000
    MAX_ODT_MEMBER_BYTES = 50 * 1024 * 1024     # 50 MB per single member
    MAX_ODT_TOTAL_BYTES = 100 * 1024 * 1024     # 100 MB total archive ceiling
    MAX_ODT_COMPRESSION_RATIO = 100.0           # Guard against high-ratio bombs (>1 MB entries)

    # -------------------------------------------------------------------------
    # Security Helpers (Image Containment, Zip-Slip, Streaming Zip-Bomb Guard)
    # -------------------------------------------------------------------------
    @classmethod
    def _resolve_local_image_asset(
        cls,
        raw_target: str,
        output_path: str,
        base_dir: Optional[str] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Resolve a local Markdown image strictly inside explicit `base_dir` (fail-closed when `base_dir is None`)."""
        cleaned = (raw_target or "").strip()
        if not cleaned or "\x00" in cleaned:
            return None, None
        if cleaned.lower().startswith(_REMOTE_URI_PREFIXES):
            return None, None

        # Fail closed on local image filesystem reads when no explicit base_dir root was granted (blocks LFI)
        if not base_dir:
            _logger.warning("Blocked local image read during ODT export with base_dir=None: %r", raw_target)
            return None, None

        norm_slashes = cleaned.replace("\\", "/")
        parts = [p for p in norm_slashes.split("/") if p]
        if ".." in parts:
            _logger.warning("Blocked parent-traversal image path during ODT export: %r", raw_target)
            return None, None

        real_root = os.path.realpath(os.path.abspath(base_dir))
        is_abs = os.path.isabs(cleaned) or bool(re.match(r"^[A-Za-z]:", cleaned))
        cand = cleaned if is_abs else os.path.join(real_root, norm_slashes)
        if not _is_within_root(cand, real_root) or not os.path.isfile(cand):
            return None, None

        _, ext = os.path.splitext(cand)
        ext_low = ext.lower()
        if ext_low not in _SUPPORTED_IMAGE_EXTS:
            return None, None

        real_primary = os.path.realpath(cand)
        if ext_low == ".svg":
            return real_primary, real_primary

        sib_svg = os.path.splitext(cand)[0] + ".svg"
        if _is_within_root(sib_svg, real_root) and os.path.isfile(sib_svg):
            return real_primary, os.path.realpath(sib_svg)

        return real_primary, None

    @classmethod
    def _validate_archive_safety(cls, zf: zipfile.ZipFile) -> None:
        """Enforce Zip-Slip path hygiene, symlink blocking, and Zip-Bomb bounds on an `.odt` archive."""
        infos = zf.infolist()
        if len(infos) > cls.MAX_ODT_FILES:
            raise ValueError(
                f"ODT archive contains too many entries ({len(infos)} > {cls.MAX_ODT_FILES})."
            )

        total_claimed = 0
        seen_names: Set[str] = set()
        seen_raw: Set[str] = set()
        for info in infos:
            raw_name = info.filename
            if "\x00" in raw_name:
                raise ValueError(f"Unsafe NUL byte in ODT archive member: {raw_name!r}")
            # Reject POSIX symlink entries inside archive
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError(f"Unsafe symlink entry in ODT archive: {raw_name!r}")
            norm_slashes = raw_name.replace("\\", "/")
            if norm_slashes.startswith("/") or re.match(r"^[A-Za-z]:", norm_slashes):
                raise ValueError(f"Zip-Slip blocked (absolute archive path): {raw_name!r}")
            segments = [seg for seg in norm_slashes.split("/") if seg]
            if ".." in segments:
                raise ValueError(f"Zip-Slip blocked (parent traversal path): {raw_name!r}")
            # Double-check POSIX normalization never escapes relative root
            if segments and posixpath.normpath("/".join(segments)).startswith(".."):
                raise ValueError(f"Zip-Slip blocked (escaped normalized path): {raw_name!r}")
            if norm_slashes in seen_raw:
                raise ValueError(f"Duplicate ZIP member entry blocked in ODT archive: {raw_name!r}")
            seen_raw.add(norm_slashes)
            if not info.is_dir():
                norm_key = posixpath.normpath(norm_slashes).lower()
                if norm_key in seen_names:
                    raise ValueError(f"Duplicate ZIP member entry blocked in ODT archive: {raw_name!r}")
                seen_names.add(norm_key)

            if info.file_size > cls.MAX_ODT_MEMBER_BYTES:
                raise ValueError(
                    f"ODT member {raw_name!r} exceeds safe member limit ({info.file_size} bytes)."
                )
            total_claimed += max(0, info.file_size)
            if total_claimed > cls.MAX_ODT_TOTAL_BYTES:
                raise ValueError(
                    f"ODT archive uncompressed size exceeds safe total limit ({cls.MAX_ODT_TOTAL_BYTES} bytes)."
                )
            if info.file_size > 256 * 1024 and info.compress_size > 0:
                ratio = info.file_size / float(info.compress_size)
                if ratio > cls.MAX_ODT_COMPRESSION_RATIO:
                    raise ValueError(
                        f"Zip-Bomb suspected in ODT member {raw_name!r} (compression ratio {ratio:.1f}x)."
                    )

    @classmethod
    def _read_zip_member_streaming(
        cls,
        zf: zipfile.ZipFile,
        member: str,
        max_bytes: Optional[int] = None,
        total_budget: Optional[List[int]] = None,
    ) -> bytes:
        """Stream-read an archive member enforcing hard byte, cumulative, and compression-ratio ceilings."""
        cap = cls.MAX_ODT_MEMBER_BYTES if max_bytes is None else int(max_bytes)
        info = zf.getinfo(member)
        if info.file_size > cap:
            raise ValueError(f"ODT member {member!r} exceeds safe byte limit ({cap} bytes).")
        chunks: List[bytes] = []
        total = 0
        try:
            with zf.open(info, "r") as stream:
                while True:
                    buf = stream.read(65536)
                    if not buf:
                        break
                    total += len(buf)
                    if total > cap:
                        raise ValueError(
                            f"ODT member {member!r} exceeded streaming decompression limit ({cap} bytes)."
                        )
                    if total_budget is not None:
                        total_budget[0] += len(buf)
                        if total_budget[0] > cls.MAX_ODT_TOTAL_BYTES:
                            raise ValueError(
                                f"ODT archive exceeded cumulative decompression limit ({cls.MAX_ODT_TOTAL_BYTES} bytes)."
                            )
                    if total > 256 * 1024 and info.compress_size > 0:
                        if (total / float(info.compress_size)) > cls.MAX_ODT_COMPRESSION_RATIO:
                            raise ValueError(
                                f"Zip-Bomb suspected during streaming read of ODT member {member!r}."
                            )
                    chunks.append(buf)
        except UnicodeDecodeError as exc:
            raise ValueError(f"Corrupt or unreadable ODT archive member {member!r}: {exc}") from exc
        except ValueError:
            raise
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError) as exc:
            raise ValueError(f"Corrupt or unreadable ODT archive member {member!r}: {exc}") from exc
        data = b"".join(chunks)
        if member.lower().endswith((".xml", ".rels", ".rdf")):
            _assert_no_xml_xxe(data, member)
        return data

    @classmethod
    def _render_mermaid_to_svg_and_png(
        cls,
        mermaid_code: str,
        tmp_dir: str,
        idx: int,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Render fenced Mermaid diagrams into local `.svg` + 600-DPI `.png` assets."""
        try:
            from .mermaid_renderer import MermaidRenderer
            from multiwriter.docx_engine.svg_vector import rasterize_svg_to_png

            svg_xml = MermaidRenderer.render_svg(mermaid_code, theme="light")
            if not svg_xml or "<svg" not in svg_xml:
                return None, None
            svg_path = os.path.join(tmp_dir, f"odt_mermaid_{idx:02d}.svg")
            png_path = os.path.join(tmp_dir, f"odt_mermaid_{idx:02d}.png")
            with open(svg_path, "w", encoding="utf-8") as fh_s:
                fh_s.write(svg_xml)

            png_ready = False
            try:
                rendered_png = MermaidRenderer.svg_to_png(svg_path, png_path, dpi=600)
                if rendered_png and os.path.isfile(rendered_png) and os.path.getsize(rendered_png) >= 64:
                    png_ready = True
            except Exception as exc:
                log_suppressed(_logger, f"ODT MermaidRenderer.svg_to_png failed for diagram {idx}", exc)

            if not png_ready:
                if rasterize_svg_to_png(svg_path, png_path, dpi=600) and os.path.isfile(png_path):
                    png_ready = True

            if os.path.isfile(svg_path):
                return svg_path, (png_path if png_ready else None)
            return None, None
        except Exception as exc:
            log_suppressed(_logger, f"ODT Mermaid rendering failed for diagram {idx}", exc)
            return None, None

    # -------------------------------------------------------------------------
    # ODF 1.2 XML Part Builders (meta.xml, styles.xml, manifest.xml)
    # -------------------------------------------------------------------------
    @classmethod
    def _build_meta_xml(cls, title: str, author: str, now_iso: str) -> str:
        esc_title = _xml_clean(title or "Document")
        esc_author = _xml_clean(author or "")
        creator_xml = (
            f"    <dc:creator>{esc_author}</dc:creator>\n"
            f"    <meta:initial-creator>{esc_author}</meta:initial-creator>\n"
            if esc_author
            else ""
        )
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<office:document-meta xmlns:office="{OFFICE_NS}" '
            f'xmlns:meta="{META_NS}" xmlns:dc="{DC_NS}" office:version="1.2">\n'
            "  <office:meta>\n"
            "    <meta:generator>Multi-Writer ODT Exporter (OASIS ODF 1.2)</meta:generator>\n"
            f"    <dc:title>{esc_title}</dc:title>\n"
            f"{creator_xml}"
            f"    <meta:creation-date>{now_iso}</meta:creation-date>\n"
            f"    <dc:date>{now_iso}</dc:date>\n"
            "  </office:meta>\n"
            "</office:document-meta>\n"
        )

    @classmethod
    def _build_styles_xml(
        cls,
        used_page_modes: Optional[List[Tuple[str, str]]] = None,
        uses_titlepage: bool = False,
    ) -> str:
        heading_sizes = {1: "20pt", 2: "16pt", 3: "13pt", 4: "12pt", 5: "11pt", 6: "10.5pt"}
        heading_colors = {
            1: "#1e3a8a",
            2: "#1e40af",
            3: "#2563eb",
            4: "#334155",
            5: "#475569",
            6: "#475569",
        }
        heading_styles = []
        for lvl in range(1, 7):
            heading_styles.append(
                f'    <style:style style:name="Heading_20_{lvl}" style:display-name="Heading {lvl}" '
                f'style:family="paragraph" style:parent-style-name="Standard" style:default-outline-level="{lvl}">\n'
                '      <style:paragraph-properties fo:margin-top="5mm" fo:margin-bottom="2.5mm" fo:keep-with-next="always"/>\n'
                f'      <style:text-properties style:font-name="Georgia" fo:font-size="{heading_sizes[lvl]}" '
                f'fo:font-weight="bold" fo:color="{heading_colors[lvl]}"/>\n'
                "    </style:style>"
            )

        extra_layouts: List[str] = []
        extra_masters: List[str] = []
        if uses_titlepage:
            extra_layouts.append(
                '    <style:page-layout style:name="MpmTitlePage">\n'
                '      <style:page-layout-properties fo:page-width="210mm" fo:page-height="297mm" '
                'style:print-orientation="portrait" fo:margin-top="25.4mm" fo:margin-bottom="25.4mm" '
                'fo:margin-left="25.4mm" fo:margin-right="25.4mm"/>\n'
                "    </style:page-layout>"
            )
            extra_masters.append(
                '    <style:master-page style:name="TitlePage" style:page-layout-name="MpmTitlePage"/>'
            )

        seen_modes = set()
        for orient, fmt in (used_page_modes or []):
            key = (orient, fmt)
            if key in seen_modes:
                continue
            seen_modes.add(key)
            o_tag = "Landscape" if orient == "landscape" else "Portrait"
            w_mm, h_mm = ("297mm", "210mm") if orient == "landscape" else ("210mm", "297mm")
            pl_name = f"Mpm{o_tag}_{fmt}"
            mp_name = f"MP_{o_tag}_{fmt}"
            odf_num_fmt = _PAGENUM_FMT_TO_ODF.get(fmt)
            num_fmt_attr = f' style:num-format="{odf_num_fmt}"' if odf_num_fmt else ""
            extra_layouts.append(
                f'    <style:page-layout style:name="{pl_name}">\n'
                f'      <style:page-layout-properties fo:page-width="{w_mm}" fo:page-height="{h_mm}" '
                f'style:print-orientation="{orient}"{num_fmt_attr} '
                'fo:margin-top="25.4mm" fo:margin-bottom="25.4mm" '
                'fo:margin-left="25.4mm" fo:margin-right="25.4mm"/>\n'
                "    </style:page-layout>"
            )
            if odf_num_fmt:
                extra_masters.append(
                    f'    <style:master-page style:name="{mp_name}" style:page-layout-name="{pl_name}">\n'
                    "      <style:footer>\n"
                    f'        <text:p text:style-name="Footer"><text:page-number style:num-format="{odf_num_fmt}">1</text:page-number></text:p>\n'
                    "      </style:footer>\n"
                    "    </style:master-page>"
                )
            else:
                extra_masters.append(
                    f'    <style:master-page style:name="{mp_name}" style:page-layout-name="{pl_name}"/>'
                )

        extra_layouts_xml = ("\n" + "\n".join(extra_layouts)) if extra_layouts else ""
        extra_masters_xml = ("\n" + "\n".join(extra_masters)) if extra_masters else ""

        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<office:document-styles xmlns:office="{OFFICE_NS}" '
            f'xmlns:style="{STYLE_NS}" xmlns:text="{TEXT_NS}" '
            f'xmlns:fo="{FO_NS}" xmlns:svg="{SVG_NS}" office:version="1.2">\n'
            "  <office:font-face-decls>\n"
            '    <style:font-face style:name="Georgia" svg:font-family="Georgia, \'Liberation Serif\', serif"/>\n'
            '    <style:font-face style:name="Consolas" svg:font-family="Consolas, \'Liberation Mono\', monospace" style:font-pitch="fixed"/>\n'
            '    <style:font-face style:name="Liberation Sans" svg:font-family="\'Liberation Sans\', Arial, sans-serif"/>\n'
            "  </office:font-face-decls>\n"
            "  <office:styles>\n"
            '    <style:default-style style:family="paragraph">\n'
            '      <style:paragraph-properties fo:orphans="2" fo:widows="2"/>\n'
            '      <style:text-properties style:font-name="Georgia" fo:font-size="11pt" fo:color="#1e293b"/>\n'
            "    </style:default-style>\n"
            '    <style:style style:name="Standard" style:family="paragraph" style:class="text">\n'
            '      <style:paragraph-properties fo:margin-top="0mm" fo:margin-bottom="3mm" fo:line-height="120%"/>\n'
            '      <style:text-properties style:font-name="Georgia" fo:font-size="11pt" fo:color="#1e293b"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Footer" style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:paragraph-properties fo:text-align="center" fo:margin-top="0mm" fo:margin-bottom="0mm"/>\n'
            '      <style:text-properties style:font-name="Georgia" fo:font-size="9pt" fo:color="#475569"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Title" style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:paragraph-properties fo:text-align="center" fo:margin-top="0mm" fo:margin-bottom="3mm" fo:keep-with-next="always"/>\n'
            '      <style:text-properties style:font-name="Georgia" fo:font-size="22pt" fo:font-weight="bold" fo:color="#1e3a8a"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Subtitle" style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:paragraph-properties fo:text-align="center" fo:margin-top="0mm" fo:margin-bottom="6mm"/>\n'
            '      <style:text-properties style:font-name="Georgia" fo:font-size="12pt" fo:font-style="italic" fo:color="#475569"/>\n'
            "    </style:style>\n"
            + "\n".join(heading_styles)
            + "\n"
            '    <style:style style:name="Quotations" style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:paragraph-properties fo:margin-left="10mm" fo:margin-right="6mm" fo:margin-top="3mm" '
            'fo:margin-bottom="3mm" fo:padding-left="3.5mm" fo:border-left="2.5pt solid #2563eb"/>\n'
            '      <style:text-properties style:font-name="Georgia" fo:font-size="10.5pt" fo:font-style="italic" fo:color="#475569"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Preformatted_20_Text" style:display-name="Preformatted Text" '
            'style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:paragraph-properties fo:background-color="#f1f5f9" fo:padding="3mm" '
            'fo:border-left="2.5pt solid #0284c7" fo:margin-top="3mm" fo:margin-bottom="3mm"/>\n'
            '      <style:text-properties style:font-name="Consolas" fo:font-size="9pt" fo:color="#0f172a"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Caption" style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:paragraph-properties fo:text-align="center" fo:margin-top="1.5mm" fo:margin-bottom="4mm"/>\n'
            '      <style:text-properties style:font-name="Georgia" fo:font-size="9.5pt" fo:font-style="italic" fo:color="#475569"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Footnote" style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:text-properties style:font-name="Georgia" fo:font-size="9.5pt" fo:color="#334155"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Bold" style:family="text">\n'
            '      <style:text-properties fo:font-weight="bold"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Italic" style:family="text">\n'
            '      <style:text-properties fo:font-style="italic"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="BoldItalic" style:family="text">\n'
            '      <style:text-properties fo:font-weight="bold" fo:font-style="italic"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Underline" style:family="text">\n'
            '      <style:text-properties style:text-underline-style="solid" style:text-underline-width="auto" style:text-underline-color="font-color"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Strikethrough" style:family="text">\n'
            '      <style:text-properties style:text-line-through-style="solid" style:text-line-through-type="single"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="InlineCode" style:family="text">\n'
            '      <style:text-properties style:font-name="Consolas" fo:font-size="9.5pt" fo:background-color="#f1f5f9" fo:color="#1e293b"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="Internet_20_link" style:display-name="Internet link" style:family="text">\n'
            '      <style:text-properties fo:color="#1d4ed8" style:text-underline-style="solid" style:text-underline-width="auto" style:text-underline-color="font-color"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="TrackedInsert" style:family="text">\n'
            '      <style:text-properties fo:color="#166534" fo:background-color="#dcfce7" style:text-underline-style="solid" style:text-underline-color="#166534"/>\n'
            "    </style:style>\n"
            '    <style:style style:name="TrackedDelete" style:family="text">\n'
            '      <style:text-properties fo:color="#991b1b" fo:background-color="#fee2e2" style:text-line-through-style="solid" style:text-line-through-type="single"/>\n'
            "    </style:style>\n"
            '    <text:list-style style:name="ListBullet">\n'
            '      <text:list-level-style-bullet text:level="1" text:bullet-char="•">\n'
            '        <style:list-level-properties text:space-before="6mm" text:min-label-width="4mm"/>\n'
            "      </text:list-level-style-bullet>\n"
            "    </text:list-style>\n"
            '    <text:list-style style:name="ListNumber">\n'
            '      <text:list-level-style-number text:level="1" style:num-suffix="." style:num-format="1">\n'
            '        <style:list-level-properties text:space-before="6mm" text:min-label-width="5mm"/>\n'
            "      </text:list-level-style-number>\n"
            "    </text:list-style>\n"
            "  </office:styles>\n"
            "  <office:automatic-styles>\n"
            '    <style:page-layout style:name="MpmPortrait">\n'
            '      <style:page-layout-properties fo:page-width="210mm" fo:page-height="297mm" '
            'style:print-orientation="portrait" fo:margin-top="25.4mm" fo:margin-bottom="25.4mm" '
            'fo:margin-left="25.4mm" fo:margin-right="25.4mm"/>\n'
            "    </style:page-layout>\n"
            '    <style:page-layout style:name="MpmLandscape">\n'
            '      <style:page-layout-properties fo:page-width="297mm" fo:page-height="210mm" '
            'style:print-orientation="landscape" fo:margin-top="25.4mm" fo:margin-bottom="25.4mm" '
            'fo:margin-left="25.4mm" fo:margin-right="25.4mm"/>\n'
            "    </style:page-layout>"
            f"{extra_layouts_xml}\n"
            "  </office:automatic-styles>\n"
            "  <office:master-styles>\n"
            '    <style:master-page style:name="Standard" style:page-layout-name="MpmPortrait"/>\n'
            '    <style:master-page style:name="Landscape" style:page-layout-name="MpmLandscape"/>'
            f"{extra_masters_xml}\n"
            "  </office:master-styles>\n"
            "</office:document-styles>\n"
        )

    @classmethod
    def _build_content_automatic_styles_xml(cls, extra_styles: Optional[List[str]] = None) -> str:
        """Build `content.xml` `<office:automatic-styles>` for master-page transitions, tables, code, and images."""
        styles: List[str] = [
            '    <style:style style:name="P_LandscapeBreak" style:family="paragraph" '
            'style:parent-style-name="Standard" style:master-page-name="Landscape"/>',
            '    <style:style style:name="P_PortraitBreak" style:family="paragraph" '
            'style:parent-style-name="Standard" style:master-page-name="Standard"/>',
            '    <style:style style:name="P_PageBreak" style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:paragraph-properties fo:break-before="page"/>\n'
            "    </style:style>",
            '    <style:style style:name="P_ImageCenter" style:family="paragraph" style:parent-style-name="Standard">\n'
            '      <style:paragraph-properties fo:text-align="center" fo:keep-with-next="always" '
            'fo:margin-top="3mm" fo:margin-bottom="1.5mm"/>\n'
            "    </style:style>",
            '    <style:style style:name="MW_Table" style:family="table">\n'
            '      <style:table-properties table:align="margins" fo:margin-top="3mm" fo:margin-bottom="3mm"/>\n'
            "    </style:style>",
            '    <style:style style:name="MW_Table_Landscape" style:family="table" style:master-page-name="Landscape">\n'
            '      <style:table-properties table:align="margins" fo:margin-top="3mm" fo:margin-bottom="3mm"/>\n'
            "    </style:style>",
            '    <style:style style:name="MW_Table_Portrait" style:family="table" style:master-page-name="Standard">\n'
            '      <style:table-properties table:align="margins" fo:margin-top="3mm" fo:margin-bottom="3mm"/>\n'
            "    </style:style>",
            '    <style:style style:name="MW_TableCol" style:family="table-column">\n'
            '      <style:table-column-properties style:use-optimal-column-width="true"/>\n'
            "    </style:style>",
            '    <style:style style:name="MW_HeaderCell" style:family="table-cell">\n'
            '      <style:table-cell-properties fo:background-color="#e2e8f0" '
            'fo:border="0.5pt solid #94a3b8" fo:padding="2mm"/>\n'
            "    </style:style>",
            '    <style:style style:name="MW_BodyCell" style:family="table-cell">\n'
            '      <style:table-cell-properties fo:border="0.5pt solid #cbd5e1" fo:padding="2mm"/>\n'
            "    </style:style>",
            '    <style:style style:name="MW_ImageFrame" style:family="graphic">\n'
            '      <style:graphic-properties style:horizontal-pos="center" style:horizontal-rel="paragraph"/>\n'
            "    </style:style>",
        ]
        for lvl in range(1, 7):
            styles.append(
                f'    <style:style style:name="H{lvl}_Landscape" style:family="paragraph" '
                f'style:parent-style-name="Heading_20_{lvl}" style:master-page-name="Landscape"/>'
            )
            styles.append(
                f'    <style:style style:name="H{lvl}_Portrait" style:family="paragraph" '
                f'style:parent-style-name="Heading_20_{lvl}" style:master-page-name="Standard"/>'
            )
        if extra_styles:
            styles.extend(extra_styles)
        return "  <office:automatic-styles>\n" + "\n".join(styles) + "\n  </office:automatic-styles>\n"

    @classmethod
    def _build_manifest_xml(cls, picture_entries: List[Tuple[str, str]]) -> str:
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<manifest:manifest xmlns:manifest="{MANIFEST_NS}" manifest:version="1.2">',
            f'  <manifest:file-entry manifest:full-path="/" manifest:version="1.2" manifest:media-type="{ODT_MIMETYPE}"/>',
            '  <manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>',
            '  <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>',
            '  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>',
        ]
        for pic_path, media_type in picture_entries:
            lines.append(
                f'  <manifest:file-entry manifest:full-path="{_xml_clean(pic_path)}" '
                f'manifest:media-type="{_xml_clean(media_type)}"/>'
            )
        lines.append("</manifest:manifest>\n")
        return "\n".join(lines)

    # -------------------------------------------------------------------------
    # Export: Markdown -> OASIS ODF 1.2 (.odt)
    # -------------------------------------------------------------------------
    @classmethod
    def export_odt(
        cls,
        markdown_text: str,
        output_path: str,
        title: str = "Document",
        author: str = "",
        base_dir: Optional[str] = None,
        bibliography: Optional[str] = None,
    ) -> str:
        """Export Markdown text to a valid OASIS ODF 1.2 `.odt` archive written atomically."""
        if not output_path or not str(output_path).strip():
            raise ValueError("Output path must not be empty.")
        if os.path.isdir(output_path):
            raise ValueError(f"Output path is a directory: {output_path!r}")
        if not output_path.lower().endswith(".odt"):
            output_path = f"{output_path}.odt"

        now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        default_author = (author or "").strip() or "Author"

        # 1. Extract footnote definitions [^id]: text from lines outside code blocks
        footnote_defs: Dict[str, str] = {}
        body_lines: List[str] = []
        in_fence_scan = False
        for raw_ln in (markdown_text or "").replace("\r\n", "\n").split("\n"):
            s = raw_ln.strip()
            if s.startswith("```"):
                in_fence_scan = not in_fence_scan
                body_lines.append(raw_ln)
                continue
            if not in_fence_scan:
                m_fn = _FOOTNOTE_DEF_RE.match(s)
                if m_fn:
                    footnote_defs[m_fn.group(1).strip()] = m_fn.group(2).strip()
                    continue
            body_lines.append(raw_ln)

        fn_counter = [0]
        referenced_footnotes = set()
        seen_bookmarks: set = set()

        def _render_link_label_odf(label_txt: str, *, bold_all: bool = False) -> str:
            sub_parts: List[str] = []
            for stok in _tokenize_odt_inline_linear(label_txt or "", include_links_and_critic=False):
                if not stok:
                    continue
                if stok.startswith("`") and stok.endswith("`") and len(stok) > 2:
                    sub_parts.append(f'<text:span text:style-name="InlineCode">{_encode_odf_text(stok[1:-1])}</text:span>')
                elif stok.startswith("***") and stok.endswith("***") and len(stok) > 6:
                    sub_parts.append(f'<text:span text:style-name="BoldItalic">{_encode_odf_text(stok[3:-3])}</text:span>')
                elif stok.startswith("**") and stok.endswith("**") and len(stok) > 4:
                    sub_parts.append(f'<text:span text:style-name="Bold">{_encode_odf_text(stok[2:-2])}</text:span>')
                elif stok.startswith("*") and stok.endswith("*") and len(stok) > 2:
                    st = "BoldItalic" if bold_all else "Italic"
                    sub_parts.append(f'<text:span text:style-name="{st}">{_encode_odf_text(stok[1:-1])}</text:span>')
                elif stok.startswith("__") and stok.endswith("__") and len(stok) > 4:
                    sub_parts.append(f'<text:span text:style-name="Underline">{_encode_odf_text(stok[2:-2])}</text:span>')
                elif stok.startswith("~~") and stok.endswith("~~") and len(stok) > 4:
                    sub_parts.append(f'<text:span text:style-name="Strikethrough">{_encode_odf_text(stok[2:-2])}</text:span>')
                elif bold_all:
                    sub_parts.append(f'<text:span text:style-name="Bold">{_encode_odf_text(stok)}</text:span>')
                else:
                    sub_parts.append(_encode_odf_text(stok))
            return "".join(sub_parts)

        def _emit_odf_link_or_plain(label_txt: str, raw_target: str, *, bold_all: bool = False) -> str:
            kind, norm_target = _classify_odt_link_target(raw_target)
            inner_xml = _render_link_label_odf(label_txt, bold_all=bold_all)
            if kind == "external":
                return (
                    f'<text:a xlink:type="simple" xlink:href="{_xml_clean(norm_target)}" '
                    f'text:style-name="Internet_20_link">{inner_xml}</text:a>'
                )
            if kind == "internal":
                return (
                    f'<text:a xlink:type="simple" xlink:href="#{_xml_clean(norm_target)}" '
                    f'text:style-name="Internet_20_link">{inner_xml}</text:a>'
                )
            return inner_xml

        def _render_inline_odf(text: str, *, bold_all: bool = False) -> str:
            parts: List[str] = []
            for tok in _tokenize_odt_inline_linear(text or "", include_links_and_critic=True):
                if not tok:
                    continue
                if tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
                    parts.append(f'<text:span text:style-name="InlineCode">{_encode_odf_text(tok[1:-1])}</text:span>')
                elif tok.startswith("{++") and tok.endswith("++}"):
                    parts.append(
                        f'<text:span text:style-name="TrackedInsert">{_encode_odf_text(tok[3:-3])}</text:span>'
                    )
                elif tok.startswith("{--") and tok.endswith("--}"):
                    parts.append(
                        f'<text:span text:style-name="TrackedDelete">{_encode_odf_text(tok[3:-3])}</text:span>'
                    )
                elif tok.startswith("{~~") and tok.endswith("~~}") and "~>" in tok:
                    old_s, new_s = tok[3:-3].split("~>", 1)
                    parts.append(
                        f'<text:span text:style-name="TrackedDelete">{_encode_odf_text(old_s)}</text:span>'
                        f'<text:span text:style-name="TrackedInsert">{_encode_odf_text(new_s)}</text:span>'
                    )
                elif tok.startswith("{>>") and tok.endswith("<<}"):
                    c_auth, c_txt = _parse_critic_comment_payload(tok[3:-3], default_author=default_author)
                    parts.append(
                        "<office:annotation>"
                        f"<dc:creator>{_xml_clean(c_auth)}</dc:creator>"
                        f"<dc:date>{now_iso}</dc:date>"
                        f"<text:p>{_encode_odf_text(c_txt)}</text:p>"
                        "</office:annotation>"
                    )
                elif tok.startswith("[^comment:") and tok.endswith("]"):
                    c_txt = tok[len("[^comment:") : -1].strip()
                    parts.append(
                        "<office:annotation>"
                        f"<dc:creator>{_xml_clean(default_author)}</dc:creator>"
                        f"<dc:date>{now_iso}</dc:date>"
                        f"<text:p>{_encode_odf_text(c_txt)}</text:p>"
                        "</office:annotation>"
                    )
                elif tok.startswith("[^") and tok.endswith("]"):
                    fn_lbl = tok[2:-1].strip()
                    if fn_lbl in footnote_defs:
                        fn_counter[0] += 1
                        fid = fn_counter[0]
                        referenced_footnotes.add(fn_lbl)
                        parts.append(
                            f'<text:note text:id="ftn{fid}" text:note-class="footnote">'
                            f"<text:note-citation>{_xml_clean(fn_lbl)}</text:note-citation>"
                            f'<text:note-body><text:p text:style-name="Footnote">'
                            f"{_encode_odf_text(footnote_defs[fn_lbl])}"
                            "</text:p></text:note-body></text:note>"
                        )
                    else:
                        parts.append(_encode_odf_text(tok))
                elif tok.startswith("[") and "](" in tok and tok.endswith(")"):
                    parsed_lnk = _parse_odt_md_link_token(tok)
                    if parsed_lnk is not None:
                        parts.append(_emit_odf_link_or_plain(parsed_lnk[0], parsed_lnk[1], bold_all=bold_all))
                    else:
                        parts.append(_encode_odf_text(tok))
                elif tok.startswith("<") and tok.endswith(">") and ":" in tok:
                    inner_u = tok[1:-1].strip()
                    kind, norm_u = _classify_odt_link_target(inner_u)
                    if kind == "external":
                        disp_lbl = norm_u[7:] if norm_u.lower().startswith("mailto:") else norm_u
                        parts.append(_emit_odf_link_or_plain(disp_lbl, norm_u, bold_all=bold_all))
                    else:
                        parts.append(_encode_odf_text(inner_u))
                elif tok.lower().startswith(("http://", "https://")):
                    url_core, trail_punct = _split_odt_bare_url_trailing_punct(tok)
                    parts.append(_emit_odf_link_or_plain(url_core, url_core, bold_all=bold_all))
                    if trail_punct:
                        if bold_all:
                            parts.append(f'<text:span text:style-name="Bold">{_encode_odf_text(trail_punct)}</text:span>')
                        else:
                            parts.append(_encode_odf_text(trail_punct))
                elif tok.startswith("***") and tok.endswith("***") and len(tok) > 6:
                    parts.append(f'<text:span text:style-name="BoldItalic">{_encode_odf_text(tok[3:-3])}</text:span>')
                elif tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
                    parts.append(f'<text:span text:style-name="Bold">{_encode_odf_text(tok[2:-2])}</text:span>')
                elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
                    st = "BoldItalic" if bold_all else "Italic"
                    parts.append(f'<text:span text:style-name="{st}">{_encode_odf_text(tok[1:-1])}</text:span>')
                elif tok.startswith("__") and tok.endswith("__") and len(tok) > 4:
                    parts.append(f'<text:span text:style-name="Underline">{_encode_odf_text(tok[2:-2])}</text:span>')
                elif tok.startswith("~~") and tok.endswith("~~") and len(tok) > 4:
                    parts.append(
                        f'<text:span text:style-name="Strikethrough">{_encode_odf_text(tok[2:-2])}</text:span>'
                    )
                else:
                    if bold_all:
                        parts.append(f'<text:span text:style-name="Bold">{_encode_odf_text(tok)}</text:span>')
                    else:
                        parts.append(_encode_odf_text(tok))
            return "".join(parts)

        body_elements: List[str] = []
        pictures_bytes: Dict[str, bytes] = {}
        picture_manifest: List[Tuple[str, str]] = []
        img_counter = [0]
        mermaid_counter = [0]
        table_counter = [0]

        current_orientation = "portrait"
        current_pagenum_fmt: Optional[str] = None
        pending_orient_switch: Optional[str] = None
        pending_pagenum_switch: Optional[Tuple[str, Optional[int]]] = None
        pending_titlepage: bool = False
        uses_titlepage = False
        used_page_modes: List[Tuple[str, str]] = []
        dynamic_auto_styles: List[str] = []
        dyn_style_counter = [0]

        def _alloc_section_style(
            parent_style: str,
            master_page_name: str,
            page_start: Optional[int] = None,
            *,
            family: str = "paragraph",
        ) -> str:
            dyn_style_counter[0] += 1
            sname = f"MW_Sec_{dyn_style_counter[0]}"
            if family == "table":
                pnum_attr = f' style:page-number="{max(1, int(page_start))}"' if page_start is not None else ""
                dynamic_auto_styles.append(
                    f'    <style:style style:name="{sname}" style:family="table" '
                    f'style:master-page-name="{master_page_name}">\n'
                    f'      <style:table-properties table:align="margins" fo:margin-top="3mm" '
                    f'fo:margin-bottom="3mm"{pnum_attr}/>\n'
                    "    </style:style>"
                )
            else:
                if page_start is not None:
                    dynamic_auto_styles.append(
                        f'    <style:style style:name="{sname}" style:family="paragraph" '
                        f'style:parent-style-name="{parent_style}" '
                        f'style:master-page-name="{master_page_name}">\n'
                        f'      <style:paragraph-properties style:page-number="{max(1, int(page_start))}"/>\n'
                        "    </style:style>"
                    )
                else:
                    dynamic_auto_styles.append(
                        f'    <style:style style:name="{sname}" style:family="paragraph" '
                        f'style:parent-style-name="{parent_style}" '
                        f'style:master-page-name="{master_page_name}"/>'
                    )
            return sname

        def _consume_pending_for_paragraph(default_style: str) -> str:
            nonlocal pending_orient_switch, pending_pagenum_switch, pending_titlepage, uses_titlepage
            if pending_titlepage:
                pending_titlepage = False
                pending_orient_switch = None
                uses_titlepage = True
                return _alloc_section_style(default_style, "TitlePage", None, family="paragraph")
            if pending_pagenum_switch is not None:
                fmt, pstart = pending_pagenum_switch
                pending_pagenum_switch = None
                pending_orient_switch = None
                o_tag = "Landscape" if current_orientation == "landscape" else "Portrait"
                used_page_modes.append((current_orientation, fmt))
                mp_name = f"MP_{o_tag}_{fmt}"
                return _alloc_section_style(default_style, mp_name, pstart, family="paragraph")
            if pending_orient_switch == "landscape":
                pending_orient_switch = None
                if current_pagenum_fmt is not None:
                    used_page_modes.append(("landscape", current_pagenum_fmt))
                    return _alloc_section_style(
                        default_style, f"MP_Landscape_{current_pagenum_fmt}", None, family="paragraph"
                    )
                return "P_LandscapeBreak" if default_style == "Standard" else default_style
            if pending_orient_switch == "portrait":
                pending_orient_switch = None
                if current_pagenum_fmt is not None:
                    used_page_modes.append(("portrait", current_pagenum_fmt))
                    return _alloc_section_style(
                        default_style, f"MP_Portrait_{current_pagenum_fmt}", None, family="paragraph"
                    )
                return "P_PortraitBreak" if default_style == "Standard" else default_style
            return default_style

        def _consume_pending_for_heading(lvl: int) -> str:
            nonlocal pending_orient_switch, pending_pagenum_switch, pending_titlepage, uses_titlepage
            parent = f"Heading_20_{lvl}"
            if pending_titlepage:
                pending_titlepage = False
                pending_orient_switch = None
                uses_titlepage = True
                return _alloc_section_style(parent, "TitlePage", None, family="paragraph")
            if pending_pagenum_switch is not None:
                fmt, pstart = pending_pagenum_switch
                pending_pagenum_switch = None
                pending_orient_switch = None
                o_tag = "Landscape" if current_orientation == "landscape" else "Portrait"
                used_page_modes.append((current_orientation, fmt))
                mp_name = f"MP_{o_tag}_{fmt}"
                return _alloc_section_style(parent, mp_name, pstart, family="paragraph")
            if pending_orient_switch == "landscape":
                pending_orient_switch = None
                if current_pagenum_fmt is not None:
                    used_page_modes.append(("landscape", current_pagenum_fmt))
                    return _alloc_section_style(
                        parent, f"MP_Landscape_{current_pagenum_fmt}", None, family="paragraph"
                    )
                return f"H{lvl}_Landscape"
            if pending_orient_switch == "portrait":
                pending_orient_switch = None
                if current_pagenum_fmt is not None:
                    used_page_modes.append(("portrait", current_pagenum_fmt))
                    return _alloc_section_style(
                        parent, f"MP_Portrait_{current_pagenum_fmt}", None, family="paragraph"
                    )
                return f"H{lvl}_Portrait"
            return parent

        def _flush_pending_orient_if_needed() -> None:
            nonlocal pending_orient_switch, pending_pagenum_switch, pending_titlepage
            if pending_titlepage or pending_pagenum_switch is not None:
                st_nm = _consume_pending_for_paragraph("Standard")
                body_elements.append(f'      <text:p text:style-name="{st_nm}"/>')
            elif pending_orient_switch == "landscape":
                st_nm = _consume_pending_for_paragraph("Standard")
                body_elements.append(f'      <text:p text:style-name="{st_nm}"/>')
            elif pending_orient_switch == "portrait":
                st_nm = _consume_pending_for_paragraph("Standard")
                body_elements.append(f'      <text:p text:style-name="{st_nm}"/>')

        # Pre-check leading titlepage / page-numbering directives before emitting Title/Author block
        lead_idx = 0
        while lead_idx < len(body_lines):
            ls = body_lines[lead_idx].strip()
            if not ls:
                lead_idx += 1
                continue
            if _SECTION_TITLEPAGE_UNNUMBERED_RE.match(ls):
                pending_titlepage = True
                lead_idx += 1
                continue
            m_lpg = _SECTION_PAGENUM_RE.match(ls)
            if m_lpg:
                l_fmt = _normalize_odt_pagenum_fmt(m_lpg.group(1))
                l_start = int(m_lpg.group(2)) if m_lpg.group(2) else None
                current_pagenum_fmt = l_fmt
                pending_pagenum_switch = (l_fmt, l_start)
                lead_idx += 1
                continue
            break
        if lead_idx > 0:
            body_lines = body_lines[lead_idx:]

        # Emit Title & Author header block if non-duplicate
        first_non_empty = next((ln.strip() for ln in body_lines if ln.strip()), "")
        first_h1_raw = first_non_empty[2:].strip() if first_non_empty.startswith("# ") else ""
        first_h1, _ = _extract_odt_heading_and_anchor(first_h1_raw) if first_h1_raw else ("", None)
        clean_title = (title or "").strip()
        if clean_title and clean_title != first_h1 and (clean_title != "Document" or not first_h1):
            t_style = _consume_pending_for_paragraph("Title")
            body_elements.append(f'      <text:p text:style-name="{t_style}">{_encode_odf_text(clean_title)}</text:p>')
        if (author or "").strip():
            a_style = _consume_pending_for_paragraph("Subtitle")
            body_elements.append(f'      <text:p text:style-name="{a_style}">{_encode_odf_text(author.strip())}</text:p>')

        def _emit_table(raw_rows: List[str]) -> None:
            nonlocal pending_orient_switch, pending_pagenum_switch, pending_titlepage, uses_titlepage
            parsed_rows: List[List[str]] = []
            for raw_idx, r in enumerate(raw_rows):
                cells = [_clean_odt_diag_cell(c) for c in _split_odt_pipe_row(r)]
                if (
                    raw_idx == 1
                    and cells
                    and all(_TABLE_SEP_CELL_RE.match(c) or set(c).issubset({"-", ":", " "}) for c in cells)
                ):
                    continue
                if cells:
                    parsed_rows.append(cells)
            if not parsed_rows:
                return
            ncols = max(len(r) for r in parsed_rows)
            if ncols <= 0:
                return
            table_counter[0] += 1
            tname = f"Table{table_counter[0]}"
            tbl_style = "MW_Table"
            if pending_titlepage:
                pending_titlepage = False
                pending_orient_switch = None
                uses_titlepage = True
                tbl_style = _alloc_section_style("MW_Table", "TitlePage", None, family="table")
            elif pending_pagenum_switch is not None:
                fmt, pstart = pending_pagenum_switch
                pending_pagenum_switch = None
                pending_orient_switch = None
                o_tag = "Landscape" if current_orientation == "landscape" else "Portrait"
                used_page_modes.append((current_orientation, fmt))
                tbl_style = _alloc_section_style("MW_Table", f"MP_{o_tag}_{fmt}", pstart, family="table")
            elif pending_orient_switch == "landscape":
                pending_orient_switch = None
                if current_pagenum_fmt is not None:
                    used_page_modes.append(("landscape", current_pagenum_fmt))
                    tbl_style = _alloc_section_style(
                        "MW_Table", f"MP_Landscape_{current_pagenum_fmt}", None, family="table"
                    )
                else:
                    tbl_style = "MW_Table_Landscape"
            elif pending_orient_switch == "portrait":
                pending_orient_switch = None
                if current_pagenum_fmt is not None:
                    used_page_modes.append(("portrait", current_pagenum_fmt))
                    tbl_style = _alloc_section_style(
                        "MW_Table", f"MP_Portrait_{current_pagenum_fmt}", None, family="table"
                    )
                else:
                    tbl_style = "MW_Table_Portrait"

            out = [
                f'      <table:table table:name="{tname}" table:style-name="{tbl_style}">',
                f'        <table:table-column table:style-name="MW_TableCol" table:number-columns-repeated="{ncols}"/>',
            ]
            for r_idx, row_cells in enumerate(parsed_rows):
                padded = row_cells + [""] * (ncols - len(row_cells))
                is_hdr = r_idx == 0
                if is_hdr:
                    out.append("        <table:table-header-rows>")
                out.append("        <table:table-row>")
                cell_style = "MW_HeaderCell" if is_hdr else "MW_BodyCell"
                for cell_txt in padded:
                    inner = _render_inline_odf(cell_txt, bold_all=is_hdr)
                    out.append(
                        f'          <table:table-cell table:style-name="{cell_style}" office:value-type="string">'
                        f'<text:p text:style-name="Standard">{inner}</text:p>'
                        "</table:table-cell>"
                    )
                out.append("        </table:table-row>")
                if is_hdr:
                    out.append("        </table:table-header-rows>")
            out.append("      </table:table>")
            body_elements.append("\n".join(out))

        def _emit_code_block(code_text: str, lang: str) -> None:
            _flush_pending_orient_if_needed()
            code_parts: List[str] = []
            code_lines = (code_text or "").split("\n")
            for idx_ln, cl in enumerate(code_lines):
                code_parts.append(_encode_odf_text(cl))
                if idx_ln < len(code_lines) - 1:
                    code_parts.append("<text:line-break/>")
            body_elements.append(
                f'      <text:p text:style-name="Preformatted_20_Text">{"".join(code_parts)}</text:p>'
            )

        def _add_picture_part(src_path: str, prefix: str = "img") -> Optional[str]:
            if not src_path or not os.path.isfile(src_path):
                return None
            ext = os.path.splitext(src_path)[1].lower()
            if ext not in _EXT_TO_MEDIA_TYPE:
                return None
            try:
                if os.path.getsize(src_path) > _MAX_ODT_IMAGE_BYTES:
                    return None
                with open(src_path, "rb") as fh:
                    raw = fh.read(_MAX_ODT_IMAGE_BYTES + 1)
            except OSError as exc:
                log_suppressed(_logger, f"Failed reading ODT image asset {src_path!r}", exc)
                return None
            if not raw or len(raw) > _MAX_ODT_IMAGE_BYTES:
                return None
            if not _detect_odt_image_magic(raw, ext):
                return None
            if ext == ".svg":
                san = _sanitize_odt_svg_bytes(raw)
                if not san:
                    return None
                raw = san
            img_counter[0] += 1
            arc_name = f"Pictures/{prefix}_{img_counter[0]:03d}{ext}"
            pictures_bytes[arc_name] = raw
            picture_manifest.append((arc_name, _EXT_TO_MEDIA_TYPE[ext]))
            return arc_name

        def _emit_image_frame(
            primary_path: str,
            svg_path: Optional[str],
            png_fallback_path: Optional[str],
            caption: str,
            prefix: str = "img",
        ) -> bool:
            _flush_pending_orient_if_needed()
            hrefs: List[str] = []
            if svg_path and os.path.isfile(svg_path):
                svg_arc = _add_picture_part(svg_path, prefix=prefix)
                if svg_arc:
                    hrefs.append(svg_arc)
            if png_fallback_path and os.path.isfile(png_fallback_path):
                png_arc = _add_picture_part(png_fallback_path, prefix=prefix)
                if png_arc:
                    hrefs.append(png_arc)
            elif not svg_path and primary_path and os.path.isfile(primary_path):
                prim_arc = _add_picture_part(primary_path, prefix=prefix)
                if prim_arc:
                    hrefs.append(prim_arc)

            if not hrefs:
                return False

            max_w = 23.5 if current_orientation == "landscape" else 15.5
            max_h = 13.5 if current_orientation == "landscape" else 18.0
            dim_src = png_fallback_path or primary_path or svg_path or ""
            w_cm, h_cm = _fit_odt_image_cm(dim_src, max_w_cm=max_w, max_h_cm=max_h)
            frame_name = f"Graphic{img_counter[0]}"
            img_tags = "".join(
                f'<draw:image xlink:href="{_xml_clean(href)}" xlink:type="simple" '
                'xlink:show="embed" xlink:actuate="onLoad"/>'
                for href in hrefs
            )
            desc_xml = f"<svg:desc>{_xml_clean(caption)}</svg:desc>" if caption else ""
            body_elements.append(
                '      <text:p text:style-name="P_ImageCenter">'
                f'<draw:frame draw:style-name="MW_ImageFrame" draw:name="{frame_name}" '
                f'text:anchor-type="as-char" svg:width="{w_cm:.3f}cm" svg:height="{h_cm:.3f}cm">'
                f"{img_tags}{desc_xml}"
                "</draw:frame></text:p>"
            )
            if caption:
                body_elements.append(
                    f'      <text:p text:style-name="Caption">{_render_inline_odf(caption)}</text:p>'
                )
            return True

        tmp_ctx = tempfile.TemporaryDirectory(prefix="multiwriter_odt_media_")
        try:
            in_code = False
            code_buf: List[str] = []
            code_lang = ""
            in_table = False
            table_rows: List[str] = []
            list_mode: Optional[str] = None  # "ul" | "ol"
            list_items: List[str] = []
            pending_caption: Optional[str] = None

            def _flush_list() -> None:
                nonlocal list_mode, list_items
                if not list_items:
                    list_mode = None
                    return
                _flush_pending_orient_if_needed()
                l_style = "ListNumber" if list_mode == "ol" else "ListBullet"
                chunks = [f'      <text:list text:style-name="{l_style}">']
                for item_txt in list_items:
                    chunks.append(
                        f'        <text:list-item><text:p text:style-name="Standard">'
                        f"{_render_inline_odf(item_txt)}"
                        "</text:p></text:list-item>"
                    )
                chunks.append("      </text:list>")
                body_elements.append("\n".join(chunks))
                list_items = []
                list_mode = None

            def _peek_following_caption(start_idx: int) -> Tuple[Optional[str], int]:
                j = start_idx
                while j < len(body_lines) and not body_lines[j].strip():
                    j += 1
                if j < len(body_lines):
                    cand = body_lines[j].strip()
                    m_cmt = _MERMAID_CAPTION_COMMENT_RE.match(cand)
                    if m_cmt:
                        return m_cmt.group(1).strip(), j + 1
                    m_fig = _ITALIC_FIGURE_CAPTION_RE.match(cand)
                    if m_fig:
                        return m_fig.group(1).strip(), j + 1
                return None, start_idx

            def _embed_mermaid(mermaid_src: str, explicit_cap: Optional[str]) -> None:
                mermaid_counter[0] += 1
                fig_idx = mermaid_counter[0]
                svg_p, png_p = cls._render_mermaid_to_svg_and_png(mermaid_src, tmp_ctx.name, fig_idx)
                if svg_p:
                    cap = _extract_mermaid_caption(mermaid_src, fig_idx, explicit_cap)
                    if _emit_image_frame(png_p or svg_p, svg_p, png_p, cap, prefix="mermaid"):
                        return
                _emit_code_block(mermaid_src, "mermaid")

            line_idx = 0
            while line_idx < len(body_lines):
                raw_ln = body_lines[line_idx]
                line_idx += 1
                stripped = raw_ln.strip()

                if stripped.startswith("```"):
                    if in_table:
                        in_table = False
                        _emit_table(table_rows)
                        table_rows = []
                    if list_mode:
                        _flush_list()
                    if in_code:
                        in_code = False
                        src_block = "\n".join(code_buf)
                        lang_block = code_lang
                        code_buf = []
                        code_lang = ""
                        if lang_block.strip().lower() == "mermaid":
                            cap_to_use = pending_caption
                            pending_caption = None
                            if not cap_to_use:
                                follow_cap, next_idx = _peek_following_caption(line_idx)
                                if follow_cap:
                                    cap_to_use = follow_cap
                                    line_idx = next_idx
                            _embed_mermaid(src_block, cap_to_use)
                        else:
                            pending_caption = None
                            _emit_code_block(src_block, lang_block)
                    else:
                        in_code = True
                        code_buf = []
                        code_lang = stripped[3:].strip()
                    continue

                if in_code:
                    code_buf.append(raw_ln)
                    continue

                if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
                    if list_mode:
                        _flush_list()
                    pending_caption = None
                    in_table = True
                    table_rows.append(stripped)
                    continue
                elif in_table:
                    in_table = False
                    _emit_table(table_rows)
                    table_rows = []

                if not stripped:
                    if list_mode:
                        _flush_list()
                    continue

                # Portrait <-> Landscape section breaks
                sec_m = _SECTION_ORIENT_RE.match(stripped)
                if sec_m:
                    if list_mode:
                        _flush_list()
                    pending_caption = None
                    target_orient = sec_m.group(1).lower()
                    if target_orient != current_orientation:
                        current_orientation = target_orient
                        pending_orient_switch = target_orient
                    continue

                # Unnumbered Title Page & Per-Section Page Numbering markers
                tp_m = _SECTION_TITLEPAGE_UNNUMBERED_RE.match(stripped)
                if tp_m:
                    if list_mode:
                        _flush_list()
                    pending_caption = None
                    pending_titlepage = True
                    continue

                pg_m = _SECTION_PAGENUM_RE.match(stripped)
                if pg_m:
                    if list_mode:
                        _flush_list()
                    pending_caption = None
                    target_fmt = _normalize_odt_pagenum_fmt(pg_m.group(1))
                    target_start = int(pg_m.group(2)) if pg_m.group(2) else None
                    current_pagenum_fmt = target_fmt
                    pending_pagenum_switch = (target_fmt, target_start)
                    continue

                cap_m = _MERMAID_CAPTION_COMMENT_RE.match(stripped)
                if cap_m:
                    pending_caption = cap_m.group(1).strip()
                    continue

                if stripped in ("---pagebreak---", "<!-- pagebreak -->", "***pagebreak***"):
                    if list_mode:
                        _flush_list()
                    pending_caption = None
                    _flush_pending_orient_if_needed()
                    body_elements.append('      <text:p text:style-name="P_PageBreak"/>')
                    continue

                # Markdown image ![alt](target)
                img_m = _MD_IMAGE_LINE_RE.match(stripped)
                if img_m:
                    if list_mode:
                        _flush_list()
                    pending_caption = None
                    alt_text = (img_m.group(1) or "").strip()
                    raw_target = (img_m.group(2) or img_m.group(3) or "").strip()
                    primary_p, svg_p = cls._resolve_local_image_asset(
                        raw_target, output_path, base_dir=base_dir
                    )
                    if primary_p:
                        png_fb: Optional[str] = None
                        if svg_p:
                            if primary_p.lower().endswith(".png"):
                                png_fb = primary_p
                            else:
                                try:
                                    from multiwriter.docx_engine.svg_vector import rasterize_svg_to_png

                                    cand_png = os.path.join(tmp_ctx.name, f"svg_fb_{img_counter[0] + 1}.png")
                                    if rasterize_svg_to_png(svg_p, cand_png, dpi=600) and os.path.isfile(cand_png):
                                        png_fb = cand_png
                                except Exception as exc:
                                    log_suppressed(_logger, f"ODT SVG PNG fallback failed for {svg_p!r}", exc)
                        if _emit_image_frame(primary_p, svg_p, png_fb, alt_text, prefix="img"):
                            continue

                # Lists
                if stripped.startswith("- ") or stripped.startswith("* "):
                    pending_caption = None
                    if list_mode == "ol":
                        _flush_list()
                    list_mode = "ul"
                    list_items.append(stripped[2:].strip())
                    continue

                ol_m = _ORDERED_LIST_RE.match(stripped)
                if ol_m:
                    pending_caption = None
                    if list_mode == "ul":
                        _flush_list()
                    list_mode = "ol"
                    list_items.append(ol_m.group(1).strip())
                    continue

                if list_mode:
                    _flush_list()

                pending_caption = None

                # Headings H1-H6 with native ODF <text:bookmark text:name="..."/>
                h_m = _HEADING_RE.match(stripped)
                if h_m:
                    lvl = min(6, max(1, len(h_m.group(1))))
                    h_style = _consume_pending_for_heading(lvl)
                    vis_h, exp_anc = _extract_odt_heading_and_anchor(h_m.group(2).strip())
                    bm_name = _alloc_odt_bookmark(exp_anc if exp_anc else _slugify_odt_heading(vis_h), seen_bookmarks)
                    body_elements.append(
                        f'      <text:h text:style-name="{h_style}" text:outline-level="{lvl}">'
                        f'<text:bookmark text:name="{_xml_clean(bm_name)}"/>'
                        f"{_render_inline_odf(vis_h)}</text:h>"
                    )
                    continue

                # Blockquote
                if stripped.startswith("> "):
                    _flush_pending_orient_if_needed()
                    body_elements.append(
                        f'      <text:p text:style-name="Quotations">{_render_inline_odf(stripped[2:].strip())}</text:p>'
                    )
                    continue

                # Standard paragraph
                p_style = _consume_pending_for_paragraph("Standard")
                body_elements.append(
                    f'      <text:p text:style-name="{p_style}">{_render_inline_odf(stripped)}</text:p>'
                )

            if in_code and code_buf:
                if code_lang.strip().lower() == "mermaid":
                    _embed_mermaid("\n".join(code_buf), pending_caption)
                else:
                    _emit_code_block("\n".join(code_buf), code_lang)
            if in_table and table_rows:
                _emit_table(table_rows)
            if list_mode:
                _flush_list()

            # Append any unreferenced footnote definitions cleanly
            unreferenced = [k for k in footnote_defs if k not in referenced_footnotes]
            if unreferenced:
                _flush_pending_orient_if_needed()
                for lbl in unreferenced:
                    fn_counter[0] += 1
                    fid = fn_counter[0]
                    body_elements.append(
                        '      <text:p text:style-name="Standard">'
                        f'<text:note text:id="ftn{fid}" text:note-class="footnote">'
                        f"<text:note-citation>{_xml_clean(lbl)}</text:note-citation>"
                        f'<text:note-body><text:p text:style-name="Footnote">'
                        f"{_encode_odf_text(footnote_defs[lbl])}"
                        "</text:p></text:note-body></text:note></text:p>"
                    )

            if bibliography and bibliography.strip():
                _flush_pending_orient_if_needed()
                body_elements.append(
                    '      <text:h text:style-name="Heading_20_1" text:outline-level="1">References</text:h>'
                )
                for ref_ln in bibliography.splitlines():
                    if ref_ln.strip():
                        body_elements.append(
                            f'      <text:p text:style-name="Standard">{_render_inline_odf(ref_ln.strip())}</text:p>'
                        )

            content_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<office:document-content xmlns:office="{OFFICE_NS}" '
                f'xmlns:style="{STYLE_NS}" xmlns:text="{TEXT_NS}" '
                f'xmlns:table="{TABLE_NS}" xmlns:draw="{DRAW_NS}" '
                f'xmlns:fo="{FO_NS}" xmlns:xlink="{XLINK_NS}" '
                f'xmlns:dc="{DC_NS}" xmlns:meta="{META_NS}" '
                f'xmlns:svg="{SVG_NS}" office:version="1.2">\n'
                + cls._build_content_automatic_styles_xml(extra_styles=dynamic_auto_styles)
                + "  <office:body>\n"
                + "    <office:text>\n"
                + "\n".join(body_elements)
                + "\n    </office:text>\n"
                + "  </office:body>\n"
                + "</office:document-content>\n"
            )

            meta_xml = cls._build_meta_xml(title=title, author=author, now_iso=now_iso)
            styles_xml = cls._build_styles_xml(
                used_page_modes=used_page_modes,
                uses_titlepage=uses_titlepage,
            )
            manifest_xml = cls._build_manifest_xml(picture_manifest)

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                # OASIS ODF 1.2 Section 3.3: mimetype MUST be first entry and stored uncompressed (ZIP_STORED)
                zi_mime = zipfile.ZipInfo("mimetype")
                zi_mime.compress_type = zipfile.ZIP_STORED
                zf.writestr(zi_mime, ODT_MIMETYPE.encode("ascii"))
                zf.writestr("META-INF/manifest.xml", manifest_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
                zf.writestr("meta.xml", meta_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
                zf.writestr("styles.xml", styles_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
                zf.writestr("content.xml", content_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
                for arc_path, img_bytes in pictures_bytes.items():
                    zf.writestr(arc_path, img_bytes, compress_type=zipfile.ZIP_DEFLATED)

            # Verify-before-overwrite: check ZIP CRC integrity and parse every core XML part before replacing disk file
            odt_payload = buf.getvalue()
            with zipfile.ZipFile(io.BytesIO(odt_payload), "r") as check_zf:
                bad_member = check_zf.testzip()
                if bad_member is not None:
                    raise ValueError(f"Generated ODT failed ZIP integrity check on member: {bad_member}")
                for xml_part in ("META-INF/manifest.xml", "meta.xml", "styles.xml", "content.xml"):
                    try:
                        ET.fromstring(check_zf.read(xml_part))
                    except ET.ParseError as exc:
                        raise ValueError(f"Generated ODT contains malformed XML in {xml_part!r}: {exc}") from exc

            atomic_write_bytes(output_path, odt_payload)
            return output_path
        finally:
            try:
                tmp_ctx.cleanup()
            except OSError as exc:
                log_suppressed(_logger, "Failed cleaning up temporary ODT media staging directory", exc)

    # -------------------------------------------------------------------------
    # Import: OASIS ODF 1.2 (.odt) -> Markdown
    # -------------------------------------------------------------------------
    @classmethod
    def _resolve_odt_style_maps(
        cls,
        content_root: ET.Element,
        styles_root: Optional[ET.Element],
    ) -> Dict[str, Any]:
        """Parse `styles.xml` and `content.xml` style trees for page orientation, numbering, inline emphasis, and list types."""
        page_layout_orient: Dict[str, str] = {}
        page_layout_num_fmt: Dict[str, Optional[str]] = {}
        master_page_orient: Dict[str, str] = {}
        master_page_num_fmt: Dict[str, Optional[str]] = {}
        master_page_is_titlepage: Dict[str, bool] = {}
        style_master_page: Dict[str, str] = {}
        style_page_number: Dict[str, int] = {}
        style_parent: Dict[str, str] = {}
        text_style_flags: Dict[str, Dict[str, bool]] = {}
        list_style_ordered: Dict[str, bool] = {}

        def _scan_styles_doc(root: Optional[ET.Element]) -> None:
            if root is None:
                return
            for pl in root.findall(f".//{{{STYLE_NS}}}page-layout"):
                pl_name = pl.get(f"{{{STYLE_NS}}}name") or ""
                props = pl.find(f"{{{STYLE_NS}}}page-layout-properties")
                if not pl_name or props is None:
                    continue
                orient = (props.get(f"{{{STYLE_NS}}}print-orientation") or "").strip().lower()
                if orient not in ("landscape", "portrait"):
                    w_mm = _parse_dimension_mm(props.get(f"{{{FO_NS}}}page-width") or "")
                    h_mm = _parse_dimension_mm(props.get(f"{{{FO_NS}}}page-height") or "")
                    orient = "landscape" if (w_mm > 0 and h_mm > 0 and w_mm > h_mm) else "portrait"
                page_layout_orient[pl_name] = orient
                raw_nfmt = (props.get(f"{{{STYLE_NS}}}num-format") or "").strip()
                if raw_nfmt in _ODF_TO_PAGENUM_FMT:
                    page_layout_num_fmt[pl_name] = _ODF_TO_PAGENUM_FMT[raw_nfmt]
                elif pl_name.endswith("_none"):
                    page_layout_num_fmt[pl_name] = "none"

            for mp in root.findall(f".//{{{STYLE_NS}}}master-page"):
                mp_name = mp.get(f"{{{STYLE_NS}}}name") or ""
                pl_ref = mp.get(f"{{{STYLE_NS}}}page-layout-name") or ""
                if mp_name:
                    inferred = page_layout_orient.get(
                        pl_ref,
                        "landscape" if "landscape" in mp_name.lower() else "portrait",
                    )
                    master_page_orient[mp_name] = inferred
                    if mp_name in ("TitlePage", "First_20_Page", "MP_TitlePage"):
                        master_page_is_titlepage[mp_name] = True
                    elif pl_ref in page_layout_num_fmt:
                        master_page_num_fmt[mp_name] = page_layout_num_fmt[pl_ref]
                    elif mp_name.endswith("_none"):
                        master_page_num_fmt[mp_name] = "none"
                    else:
                        # Check footer <text:page-number style:num-format="..."/> as fallback
                        pg_el = mp.find(f".//{{{TEXT_NS}}}page-number")
                        if pg_el is not None:
                            fnf = (pg_el.get(f"{{{STYLE_NS}}}num-format") or "").strip()
                            if fnf in _ODF_TO_PAGENUM_FMT:
                                master_page_num_fmt[mp_name] = _ODF_TO_PAGENUM_FMT[fnf]

            for st in root.findall(f".//{{{STYLE_NS}}}style"):
                s_name = st.get(f"{{{STYLE_NS}}}name") or ""
                if not s_name:
                    continue
                mp_ref = st.get(f"{{{STYLE_NS}}}master-page-name")
                if mp_ref:
                    style_master_page[s_name] = mp_ref
                parent_ref = st.get(f"{{{STYLE_NS}}}parent-style-name")
                if parent_ref:
                    style_parent[s_name] = parent_ref

                pprops = st.find(f"{{{STYLE_NS}}}paragraph-properties")
                if pprops is not None:
                    raw_pnum = (pprops.get(f"{{{STYLE_NS}}}page-number") or "").strip()
                    if raw_pnum.isdigit():
                        style_page_number[s_name] = int(raw_pnum)

                tblprops = st.find(f"{{{STYLE_NS}}}table-properties")
                if tblprops is not None:
                    raw_tnum = (tblprops.get(f"{{{STYLE_NS}}}page-number") or "").strip()
                    if raw_tnum.isdigit():
                        style_page_number[s_name] = int(raw_tnum)

                tprops = st.find(f"{{{STYLE_NS}}}text-properties")
                if tprops is not None:
                    fw = (tprops.get(f"{{{FO_NS}}}font-weight") or "").strip().lower()
                    fs = (tprops.get(f"{{{FO_NS}}}font-style") or "").strip().lower()
                    ul = (tprops.get(f"{{{STYLE_NS}}}text-underline-style") or "").strip().lower()
                    lt = (tprops.get(f"{{{STYLE_NS}}}text-line-through-style") or "").strip().lower()
                    fn = (tprops.get(f"{{{STYLE_NS}}}font-name") or "").strip().lower()
                    text_style_flags[s_name] = {
                        "bold": fw in ("bold", "700", "600") or s_name in ("Bold", "BoldItalic"),
                        "italic": fs in ("italic", "oblique") or s_name in ("Italic", "BoldItalic"),
                        "underline": (ul not in ("", "none")) or s_name == "Underline",
                        "strike": (lt not in ("", "none")) or s_name == "Strikethrough",
                        "code": ("mono" in fn or "consolas" in fn or "courier" in fn) or s_name == "InlineCode",
                        "tracked_ins": s_name == "TrackedInsert",
                        "tracked_del": s_name == "TrackedDelete",
                    }

            for ls in root.findall(f".//{{{TEXT_NS}}}list-style"):
                ls_name = ls.get(f"{{{STYLE_NS}}}name") or ""
                if ls_name:
                    has_num = ls.find(f"{{{TEXT_NS}}}list-level-style-number") is not None
                    list_style_ordered[ls_name] = has_num

        _scan_styles_doc(styles_root)
        _scan_styles_doc(content_root)

        return {
            "master_page_orient": master_page_orient,
            "master_page_num_fmt": master_page_num_fmt,
            "master_page_is_titlepage": master_page_is_titlepage,
            "style_master_page": style_master_page,
            "style_page_number": style_page_number,
            "style_parent": style_parent,
            "text_style_flags": text_style_flags,
            "list_style_ordered": list_style_ordered,
        }

    @classmethod
    def _extract_odf_inline_markdown(
        cls,
        elem: ET.Element,
        style_maps: Dict[str, Any],
        footnotes_out: Dict[str, str],
        *,
        is_heading: bool = False,
        is_code_block: bool = False,
    ) -> str:
        """Recursively convert ODF inline children (`<text:span>`, `<text:s>`, `<text:note>`, etc.) to Markdown."""
        t_flags = style_maps["text_style_flags"]

        def _walk(node: ET.Element) -> str:
            pieces: List[str] = []
            if node.text:
                pieces.append(node.text)
            for child in node:
                tag = child.tag
                if tag == f"{{{TEXT_NS}}}s":
                    raw_c = child.get(f"{{{TEXT_NS}}}c") or "1"
                    count = int(raw_c) if raw_c.isdigit() else 1
                    pieces.append(" " * max(1, min(count, 200)))
                elif tag == f"{{{TEXT_NS}}}tab":
                    pieces.append("\t")
                elif tag == f"{{{TEXT_NS}}}line-break":
                    pieces.append("\n")
                elif tag == f"{{{TEXT_NS}}}span":
                    sname = child.get(f"{{{TEXT_NS}}}style-name") or ""
                    inner = _walk(child)
                    if not inner or is_code_block:
                        pieces.append(inner)
                    else:
                        fl = t_flags.get(sname) or {}
                        if fl.get("tracked_ins") or sname == "TrackedInsert":
                            pieces.append(f"{{++{inner}++}}")
                        elif fl.get("tracked_del") or sname == "TrackedDelete":
                            pieces.append(f"{{--{inner}--}}")
                        elif fl.get("code") or sname == "InlineCode":
                            pieces.append(f"`{inner}`")
                        elif is_heading:
                            pieces.append(inner)
                        elif fl.get("bold") and fl.get("italic"):
                            pieces.append(f"***{inner}***")
                        elif fl.get("bold"):
                            pieces.append(f"**{inner}**")
                        elif fl.get("italic"):
                            pieces.append(f"*{inner}*")
                        elif fl.get("strike"):
                            pieces.append(f"~~{inner}~~")
                        elif fl.get("underline"):
                            pieces.append(f"__{inner}__")
                        else:
                            pieces.append(inner)
                elif tag == f"{{{TEXT_NS}}}a":
                    raw_href = (child.get(f"{{{XLINK_NS}}}href") or "").strip()
                    inner = _walk(child)
                    kind, norm_target = _classify_odt_link_target(raw_href)
                    if kind == "external" and inner:
                        pieces.append(f"[{inner}]({norm_target})")
                    elif kind == "internal" and inner:
                        pieces.append(f"[{inner}](#{norm_target})")
                    else:
                        pieces.append(inner)
                elif tag in (
                    f"{{{TEXT_NS}}}bookmark",
                    f"{{{TEXT_NS}}}bookmark-start",
                    f"{{{TEXT_NS}}}bookmark-end",
                ):
                    pieces.append("")
                elif tag == f"{{{TEXT_NS}}}note":
                    cit_el = child.find(f"{{{TEXT_NS}}}note-citation")
                    body_el = child.find(f"{{{TEXT_NS}}}note-body")
                    raw_lbl = ("".join(cit_el.itertext()).strip() if cit_el is not None else "") or str(len(footnotes_out) + 1)
                    note_txt = "".join(body_el.itertext()).strip() if body_el is not None else ""
                    lbl = raw_lbl
                    if note_txt:
                        if lbl in footnotes_out and footnotes_out[lbl] != note_txt:
                            suffix = 2
                            while f"{raw_lbl}-{suffix}" in footnotes_out:
                                suffix += 1
                            lbl = f"{raw_lbl}-{suffix}"
                        footnotes_out[lbl] = note_txt
                    pieces.append(f"[^{lbl}]")
                elif tag == f"{{{OFFICE_NS}}}annotation":
                    creator_el = child.find(f"{{{DC_NS}}}creator")
                    c_auth = "".join(creator_el.itertext()).strip() if creator_el is not None else ""
                    p_texts = ["".join(p.itertext()).strip() for p in child.findall(f"{{{TEXT_NS}}}p")]
                    c_body = " ".join(pt for pt in p_texts if pt)
                    if c_body:
                        if c_auth:
                            pieces.append(f"{{>>{c_auth}: {c_body}<<}}")
                        else:
                            pieces.append(f"{{>>{c_body}<<}}")
                elif tag == f"{{{DRAW_NS}}}frame":
                    img_el = child.find(f"{{{DRAW_NS}}}image")
                    desc_el = child.find(f"{{{SVG_NS}}}desc")
                    href = img_el.get(f"{{{XLINK_NS}}}href", "") if img_el is not None else ""
                    alt = ("".join(desc_el.itertext()).strip() if desc_el is not None else "") or (
                        child.get(f"{{{DRAW_NS}}}name") or "image"
                    )
                    if href:
                        pieces.append(f"![{alt}]({href})")
                else:
                    pieces.append(_walk(child))

                if child.tail:
                    pieces.append(child.tail)
            return "".join(pieces)

        return _walk(elem)

    @classmethod
    def import_odt(cls, odt_path: str) -> str:
        """Safely import an `.odt` archive back into Markdown (headings, lists, tables, landscape transitions, footnotes)."""
        if not odt_path or not os.path.exists(odt_path):
            raise FileNotFoundError(f"ODT file not found: {odt_path}")

        try:
            zf_ctx = zipfile.ZipFile(odt_path, "r")
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Corrupt or unreadable ODT archive {os.path.basename(odt_path)!r}: {exc}") from exc

        with zf_ctx as zf:
            try:
                cls._validate_archive_safety(zf)
                names = set(zf.namelist())
                if "content.xml" not in names:
                    raise ValueError("Invalid ODT format: content.xml missing")
                total_budget = [0]
                xml_cache: Dict[str, bytes] = {}
                # Pre-flight stream-check and XXE/DTD-screen ALL .xml/.rels/.rdf members BEFORE ET.fromstring()
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    if info.filename.lower().endswith((".xml", ".rels", ".rdf")):
                        xml_cache[info.filename] = cls._read_zip_member_streaming(
                            zf, info.filename, total_budget=total_budget
                        )
                content_bytes = xml_cache["content.xml"]
                styles_bytes = xml_cache.get("styles.xml")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Corrupt or unreadable ODT archive {os.path.basename(odt_path)!r}: {exc}") from exc
            except ValueError:
                raise
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError) as exc:
                raise ValueError(f"Corrupt or unreadable ODT archive {os.path.basename(odt_path)!r}: {exc}") from exc

        try:
            content_root = ET.fromstring(content_bytes)
        except ET.ParseError as exc:
            raise ValueError(f"Malformed XML in ODT archive 'content.xml': {exc}") from exc
        styles_root: Optional[ET.Element] = None
        if styles_bytes:
            try:
                styles_root = ET.fromstring(styles_bytes)
            except ET.ParseError as exc:
                log_suppressed(_logger, f"Corrupt styles.xml in {odt_path!r}; continuing with defaults", exc)
                styles_root = None
        style_maps = cls._resolve_odt_style_maps(content_root, styles_root)

        body_text = content_root.find(f".//{{{OFFICE_NS}}}body/{{{OFFICE_NS}}}text")
        if body_text is None:
            return ""

        md_blocks: List[str] = []
        footnotes_out: Dict[str, str] = {}
        active_orient = "portrait"
        active_pagenum_fmt: Optional[str] = None

        def _maybe_switch_orientation(style_name: str) -> None:
            nonlocal active_orient, active_pagenum_fmt
            if not style_name:
                return
            mp_name = style_maps["style_master_page"].get(style_name)
            start_num = style_maps["style_page_number"].get(style_name)
            if not mp_name:
                return
            if style_maps["master_page_is_titlepage"].get(mp_name):
                md_blocks.append("<!-- section:titlepage-unnumbered -->")
            else:
                target_fmt = style_maps["master_page_num_fmt"].get(mp_name)
                if target_fmt and (target_fmt != active_pagenum_fmt or start_num is not None):
                    if start_num is not None:
                        md_blocks.append(f"<!-- section:page-number {target_fmt} start={start_num} -->")
                    else:
                        md_blocks.append(f"<!-- section:page-number {target_fmt} -->")
                    active_pagenum_fmt = target_fmt
            target_orient = style_maps["master_page_orient"].get(
                mp_name,
                "landscape" if "landscape" in mp_name.lower() else "portrait",
            )
            if target_orient != active_orient:
                md_blocks.append(f"<!-- section:{target_orient} -->")
                active_orient = target_orient

        def _is_style_or_parent(style_name: str, target_names: Tuple[str, ...]) -> bool:
            cur = style_name
            seen = set()
            while cur and cur not in seen:
                if cur in target_names:
                    return True
                seen.add(cur)
                cur = style_maps["style_parent"].get(cur, "")
            return False

        def _extract_list_lines(list_el: ET.Element, depth: int = 0) -> List[str]:
            lname = list_el.get(f"{{{TEXT_NS}}}style-name") or ""
            is_ordered = style_maps["list_style_ordered"].get(
                lname, "number" in lname.lower()
            )
            indent = "  " * min(depth, 6)
            out_l: List[str] = []
            for idx_li, li in enumerate(list_el.findall(f"./{{{TEXT_NS}}}list-item"), 1):
                p_parts = [
                    cls._extract_odf_inline_markdown(p_el, style_maps, footnotes_out).strip()
                    for p_el in li.findall(f"./{{{TEXT_NS}}}p")
                ]
                item_txt = " ".join(p for p in p_parts if p).strip()
                if item_txt:
                    prefix = f"{idx_li}. " if is_ordered else "- "
                    out_l.append(f"{indent}{prefix}{item_txt}")
                for nested in li.findall(f"./{{{TEXT_NS}}}list"):
                    out_l.extend(_extract_list_lines(nested, depth + 1))
            return out_l

        def _process_container(container: ET.Element, depth: int = 0) -> None:
            if depth > 16:
                return
            for child in container:
                tag = child.tag
                if tag == f"{{{TEXT_NS}}}section":
                    _process_container(child, depth + 1)
                elif tag == f"{{{TEXT_NS}}}h":
                    sname = child.get(f"{{{TEXT_NS}}}style-name") or ""
                    _maybe_switch_orientation(sname)
                    raw_lvl = child.get(f"{{{TEXT_NS}}}outline-level") or "1"
                    lvl = max(1, min(6, int(raw_lvl))) if raw_lvl.isdigit() else 1
                    txt = cls._extract_odf_inline_markdown(
                        child, style_maps, footnotes_out, is_heading=True
                    ).strip()
                    if txt:
                        md_blocks.append(f"{'#' * lvl} {txt}")

                elif tag == f"{{{TEXT_NS}}}p":
                    sname = child.get(f"{{{TEXT_NS}}}style-name") or ""
                    _maybe_switch_orientation(sname)
                    if sname == "P_PageBreak":
                        md_blocks.append("---pagebreak---")
                        continue
                    is_code = _is_style_or_parent(sname, ("Preformatted_20_Text", "MW_CodeBlock"))
                    is_quote = _is_style_or_parent(sname, ("Quotations", "MW_Blockquote"))
                    if is_code:
                        raw_code = cls._extract_odf_inline_markdown(
                            child, style_maps, footnotes_out, is_code_block=True
                        )
                        if raw_code.strip():
                            md_blocks.append(f"```\n{raw_code.rstrip()}\n```")
                        continue
                    txt = cls._extract_odf_inline_markdown(child, style_maps, footnotes_out).strip()
                    if not txt:
                        continue
                    if sname == "Title":
                        md_blocks.append(f"# {txt}")
                    elif is_quote:
                        md_blocks.append(f"> {txt}")
                    else:
                        md_blocks.append(txt)

                elif tag == f"{{{TEXT_NS}}}list":
                    l_lines = _extract_list_lines(child, depth=0)
                    if l_lines:
                        md_blocks.append("\n".join(l_lines))

                elif tag == f"{{{TABLE_NS}}}table":
                    tstyle = child.get(f"{{{TABLE_NS}}}style-name") or ""
                    _maybe_switch_orientation(tstyle)
                    all_rows: List[ET.Element] = []
                    for sub in child:
                        if sub.tag == f"{{{TABLE_NS}}}table-header-rows":
                            all_rows.extend(sub.findall(f"./{{{TABLE_NS}}}table-row"))
                        elif sub.tag == f"{{{TABLE_NS}}}table-row":
                            all_rows.append(sub)
                    t_lines: List[str] = []
                    for r_idx, row in enumerate(all_rows):
                        cells: List[str] = []
                        for cell in row:
                            if cell.tag not in (
                                f"{{{TABLE_NS}}}table-cell",
                                f"{{{TABLE_NS}}}covered-table-cell",
                            ):
                                continue
                            raw_rep = cell.get(f"{{{TABLE_NS}}}number-columns-repeated") or "1"
                            rep = max(1, min(64, int(raw_rep))) if raw_rep.isdigit() else 1
                            if cell.tag == f"{{{TABLE_NS}}}covered-table-cell":
                                cell_txt = ""
                            else:
                                cell_ps = [
                                    cls._extract_odf_inline_markdown(
                                        cp, style_maps, footnotes_out, is_heading=(r_idx == 0)
                                    ).strip()
                                    for cp in cell.findall(f"./{{{TEXT_NS}}}p")
                                ]
                                cell_txt = " ".join(cp for cp in cell_ps if cp).replace("\n", " ").strip()
                            # Avoid trailing empty repetition explosion on LibreOffice default repeated empty cells
                            if not cell_txt and rep > 8:
                                rep = 1
                            cells.extend([cell_txt] * rep)
                        if cells:
                            t_lines.append("| " + " | ".join(cells) + " |")
                            if r_idx == 0:
                                t_lines.append("| " + " | ".join(["---"] * len(cells)) + " |")
                    if t_lines:
                        md_blocks.append("\n".join(t_lines))

        _process_container(body_text)

        if footnotes_out:
            fn_lines = [f"[^{lbl}]: {body}" for lbl, body in footnotes_out.items()]
            md_blocks.append("\n".join(fn_lines))

        return "\n\n".join(md_blocks)
