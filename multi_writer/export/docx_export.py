r"""
Multi-Writer — CodexPage & BlueprintShelf: `.docx`/`.odt`/`.rtf` Editorial Engine
==============================================================================
Module:       multi_writer.export.docx_export
Layer:        Exporters — CodexPage / BlueprintShelf (`.docx`/`.odt`/`.rtf`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`zipfile`, `xml.etree`, `html`, `re`, `datetime`);
              `multi_writer.utils.syntax_highlighter`; optional `python-docx`

Purpose:
    Provides bidirectional `.docx` (ISO/IEC 29500 OOXML), `.odt`, and `.rtf`
    import/export alongside manuscript TOC generation, readability scoring,
    CriticMarkup tracked changes (`<w:ins>`/`<w:del>`), margin comments,
    footnotes/endnotes, bookmarks, and BlueprintShelf batch mail merge.

Security & Rootless Invariants:
    - Routes review-annotated documents to the pure-Python ISO/IEC 29500 OOXML
      emitter so `comments.xml`, `footnotes.xml`, and `.rels` stay repair-free.
    - Enforces 50 MiB XML member caps against Zip-Bombs and `os.path.realpath`
      containment on mail-merge outputs to block path traversal.

Key Exports:
    - `DocxEngine`, `list_tracked_changes`, `accept_all_changes`,
      `reject_all_changes`, `resolve_change_at`, `extract_docx_comments`,
      `render_mail_merge`
"""

import os
import re
import io
import math
import hashlib
import logging
import posixpath
import tempfile
import zipfile
import zlib
import datetime
import html
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional, Tuple

from ..core.recovery import atomic_write, atomic_write_bytes
from ..core.security import PathSecurity
from ..utils.syntax_highlighter import (
    CODE_BLOCK_FONT_SIZE_PT,
    LIGHT_PALETTE,
    format_language_badge,
    normalize_language,
    tokenize_code,
)

try:
    from multiwriter.docx_engine.omml_converter import (
        OMML_NS as _OMML_URI,
        build_display_equation_omml_plan,
        is_complex_inline_math,
        latex_equation_to_omml_paras,
        latex_inline_to_omml,
        latex_to_omml_xml,
        omml_eqarr_rows_to_latex,
        omml_to_latex,
    )
except Exception:
    _OMML_URI = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    build_display_equation_omml_plan = None
    is_complex_inline_math = None
    latex_equation_to_omml_paras = None
    latex_inline_to_omml = None
    latex_to_omml_xml = None
    omml_eqarr_rows_to_latex = None
    omml_to_latex = None

try:
    from ..core.logging_utils import get_logger, log_suppressed
    _logger = get_logger("multi_writer.export.docx_export")
except Exception:
    _logger = logging.getLogger("multi_writer.export.docx_export")

    def log_suppressed(logger, context, exc, *, level=logging.DEBUG):
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)


_INVALID_XML_CTRL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]"
)
_XML_XXE_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_XXE_TEXT_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _assert_no_xml_xxe(xml_bytes: bytes, member_name: str = "XML") -> None:
    """Fail-closed guard blocking XML <!DOCTYPE / <!ENTITY (XXE & Billion-Laughs) declarations across all encodings."""
    if not xml_bytes:
        return
    if _XML_XXE_RE.search(xml_bytes):
        raise ValueError(
            f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in {member_name!r}."
        )
    if b"\x00" in xml_bytes:
        if _XML_XXE_RE.search(xml_bytes.replace(b"\x00", b"")):
            raise ValueError(
                f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in {member_name!r}."
            )
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        decoded = xml_bytes.decode(enc, errors="replace")
        if _XML_XXE_TEXT_RE.search(decoded):
            raise ValueError(
                f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in {member_name!r}."
            )
        if enc.startswith("utf-16") and len(xml_bytes) > 1:
            if _XML_XXE_TEXT_RE.search(xml_bytes[1:].decode(enc, errors="replace")):
                raise ValueError(
                    f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in {member_name!r}."
                )
_CRITIC_CHANGE_RE = re.compile(
    r"\{\+\+(?P<ins>.*?)\+\+\}|\{--(?P<del>.*?)--\}|\{~~(?P<sub_old>.*?)~>(?P<sub_new>.*?)~~\}",
    re.DOTALL,
)
_CRITIC_COMMENT_RE = re.compile(r"\{>>(.*?)<<\}", re.DOTALL)
_FENCED_CODE_SPAN_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_MATH_CURRENCY_GUARD_RE = re.compile(
    r"^\d[\d,.]*(?:\s*[-–—]\s*|\s+(?:to|and|or|per|for|in|at|of|million|billion|k|M|B)\b)",
    re.IGNORECASE,
)

_HYPERLINK_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
_HYPERLINK_COLOR_HEX = "1D4ED8"
_MD_HEADING_LINE_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_HEADING_ANCHOR_RE = re.compile(r"\s*\{#([A-Za-z0-9_.:-]+)\}\s*$")
_LINK_CTRL_WS_RE = re.compile(r"[\x00-\x20\x7f]+")
_SAFE_EXT_URL_RE = re.compile(r"^(?:https?://\S|ftp://\S|mailto:\S)", re.IGNORECASE)
_MD_LINK_TOKEN_RE_STR = r"(?<!\!)\[[^\]]+\]\((?:[^()\n]|\([^()\n]*\))+\)"
_ANGLE_AUTOLINK_RE_STR = r"<(?:https?://|mailto:|ftp://|javascript:|data:|vbscript:)[^<>\s]+>"
_BARE_URL_RE_STR = r"https?://[^\s<>]+"
_DOCX_TC_PLACEHOLDER_RE = re.compile(r"%%MW_TC_\d+%%")
_DOCX_ANGLE_AUTOLINK_RE = re.compile(_ANGLE_AUTOLINK_RE_STR, re.IGNORECASE)
_DOCX_BARE_URL_RE = re.compile(_BARE_URL_RE_STR, re.IGNORECASE)
_DOCX_FOOTNOTE_ID_RE = re.compile(r"[a-zA-Z0-9_\-]+")
_LINK_LABEL_INLINE_RE = re.compile(
    r"(`[^`\n]+?`|\*\*\*[^*]+?\*\*\*|\*\*[^*]+?\*\*|\*[^*]+?\*|~~[^~]+?~~)"
)


def _classify_markdown_link_target(raw_target: str) -> Tuple[str, str]:
    """Classify a link target into `('external', url)`, `('internal', anchor)`, or `('unsafe', '')`.

    Strictly allows ONLY `http://`, `https://`, `mailto:`, `ftp://`, and internal `#anchor`.
    Blocks `javascript:`, `data:`, `vbscript:`, `file:`, protocol-relative `//`, and control/entity smuggling.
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

    compact = _LINK_CTRL_WS_RE.sub("", decoded).strip()
    if not compact or compact.startswith("//"):
        return ("unsafe", "")

    if raw.startswith("#") and compact.startswith("#"):
        anchor = raw[1:].strip()
        if anchor and not re.search(r"[\s\x00-\x1f\x7f]", anchor):
            return ("internal", anchor)
        return ("unsafe", "")

    if _SAFE_EXT_URL_RE.match(raw) and _SAFE_EXT_URL_RE.match(compact):
        return ("external", raw)

    return ("unsafe", "")


def _parse_md_link_token(tok: str) -> Optional[Tuple[str, str]]:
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


def _split_bare_url_trailing_punct(raw_url: str) -> Tuple[str, str]:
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


def _extract_heading_and_anchor(raw_heading: str) -> Tuple[str, Optional[str]]:
    """Strip trailing `{#anchor-id}` from a Markdown heading and return `(visible_text, explicit_anchor)`."""
    s = (raw_heading or "").strip()
    m = _HEADING_ANCHOR_RE.search(s)
    if m:
        return s[: m.start()].rstrip(), m.group(1).strip()
    return s, None


def _slugify_heading(text: str) -> str:
    """Compute a clean lowercase ASCII slug from heading text (stripping inline Markdown)."""
    s = str(text or "")
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[`*_~]", "", s)
    slug = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return slug or "section"


def _sanitize_docx_bookmark(raw_anchor: str) -> str:
    """Sanitize an anchor or heading slug into a valid ISO/IEC 29500 Word bookmark name (<=40 chars)."""
    raw = (raw_anchor or "").strip().lstrip("#")
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", raw).strip("_").lower()
    if not cleaned:
        return "section"
    name = cleaned if cleaned[0].isalpha() else f"bm_{cleaned}"
    if len(name) > 40:
        digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:8]
        name = f"{name[:31]}_{digest}"
    return name


def _alloc_unique_bookmark(raw_anchor: str, seen: set) -> str:
    """Allocate a unique <=40-char Word bookmark name within a document."""
    base = _sanitize_docx_bookmark(raw_anchor)
    if base not in seen:
        seen.add(base)
        return base
    idx = 2
    while True:
        suffix = f"_{idx}"
        cand = f"{base[: 40 - len(suffix)]}{suffix}"
        if cand not in seen:
            seen.add(cand)
            return cand
        idx += 1


_INLINE_DOLLAR_MATH_RE_STR = (
    r"(?<!\\)\$(?!\$)(?:[^\s$\\]|\\.)(?:(?:[^$\n\\]|\\.)*?(?:[^\s$\\]|\\.))?(?<!\\)\$"
)
_INLINE_PAREN_MATH_RE_STR = r"(?<!\\)\\\((?:[^\\\n]|\\(?![\)\n]))+?\\\)"
_DISPLAY_MATH_ENV_NAMES = (
    "equation", "equation*",
    "align", "align*", "aligned",
    "gather", "gather*", "gathered",
    "split",
    "multline", "multline*",
    "flalign", "flalign*",
    "alignat", "alignat*",
    "eqnarray", "eqnarray*",
    "subequations",
    "displaymath",
    "cases", "dcases", "rcases", "cases*",
    "pmatrix", "bmatrix", "vmatrix", "Bmatrix", "Vmatrix", "matrix",
)
_DISPLAY_MATH_BEGIN_RE = re.compile(
    r"^\\begin\{(" + "|".join(re.escape(e) for e in _DISPLAY_MATH_ENV_NAMES) + r")\}"
)


def _is_probable_inline_math(inner: str) -> bool:
    """Return True iff `$inner$` is genuine inline LaTeX math (not a currency span like `$50-$100`)."""
    s = (inner or "").strip()
    if not s or inner != s:
        return False
    if _INLINE_MATH_CURRENCY_GUARD_RE.match(s):
        return False
    return True


def _extract_inline_math_inner(tok: str) -> Optional[str]:
    """Return inner LaTeX math if `tok` is valid `$...$` or `\\(...\\)` inline math, else None."""
    if not tok:
        return None
    if tok.startswith(r"\(") and tok.endswith(r"\)") and len(tok) > 4:
        inner = tok[2:-2].strip()
        return inner if inner else None
    if tok.startswith("$") and tok.endswith("$") and not tok.startswith("$$") and len(tok) > 2:
        inner = tok[1:-1]
        if _is_probable_inline_math(inner):
            return inner
    return None


def _serialize_omml_elem(el) -> str:
    """Serialize an lxml or ElementTree OMML element to a UTF-8 XML string cleanly."""
    if isinstance(el, ET.Element):
        return ET.tostring(el, encoding="unicode")
    from lxml import etree as _lxml_etree

    return _lxml_etree.tostring(el, encoding="unicode")


def _xml_safe_text(val: str) -> str:
    """Strip XML 1.0 illegal control characters before escaping."""
    return _INVALID_XML_CTRL_RE.sub("", str(val or ""))


def _parse_critic_comment(inner: str, default_author: str = "Reviewer") -> Tuple[str, str]:
    """Parse `{>>Author: comment text<<}` or `{>>comment text<<}` into `(author, comment_text)`."""
    cleaned = (inner or "").strip()
    m = re.match(r"^([^:\n]{1,60}):\s*(.+)$", cleaned, re.DOTALL)
    if m:
        cand_author = m.group(1).strip()
        cand_text = m.group(2).strip()
        if cand_author and cand_text and not cand_author.lower().startswith(("http", "https", "ftp")):
            return cand_author, cand_text
    return (default_author or "Reviewer").strip() or "Reviewer", cleaned


def _fenced_code_ranges(text: str) -> List[Tuple[int, int]]:
    """Strictly O(N) fenced code range finder replacing quadratic `````.*?````` regex."""
    src = text or ""
    if "```" not in src:
        return []
    ranges: List[Tuple[int, int]] = []
    pos = 0
    n = len(src)
    while pos < n:
        start = src.find("```", pos)
        if start == -1:
            break
        end = src.find("```", start + 3)
        if end == -1:
            break
        ranges.append((start, end + 3))
        pos = end + 3
    return ranges


def _iter_critic_changes_linear(src: str) -> List[Tuple[int, int, str, str, str]]:
    """Strictly O(N) monotonic-watermark scanner for ``{++...++}``, ``{--...--}``, ``{~~...~>...~~}``."""
    if not src or "{" not in src:
        return []
    openers: List[str] = []
    if "++}" in src:
        openers.append(r"\+\+")
    if "--}" in src:
        openers.append("--")
    if "~~}" in src and "~>" in src:
        openers.append("~~")
    if not openers:
        return []
    open_re = re.compile(r"\{(?:" + "|".join(openers) + r")")
    wm: Dict[str, int] = {}

    def _next(delim: str, start_pos: int) -> int:
        cached = wm.get(delim, -2)
        if cached == -1:
            return -1
        if cached < start_pos:
            cached = src.find(delim, start_pos)
            wm[delim] = cached
        return cached

    out: List[Tuple[int, int, str, str, str]] = []
    pos = 0
    n = len(src)
    while pos < n:
        m = open_re.search(src, pos)
        if not m:
            break
        idx = m.start()
        tok = src[idx : idx + 3]
        if tok == "{++":
            cl = _next("++}", idx + 3)
            if cl != -1:
                out.append((idx, cl + 3, "ins", "", src[idx + 3 : cl]))
                pos = cl + 3
                continue
        elif tok == "{--":
            cl = _next("--}", idx + 3)
            if cl != -1:
                out.append((idx, cl + 3, "del", src[idx + 3 : cl], ""))
                pos = cl + 3
                continue
        elif tok == "{~~":
            arr = _next("~>", idx + 3)
            if arr != -1:
                cl = _next("~~}", arr + 2)
                if cl != -1:
                    out.append((idx, cl + 3, "sub", src[idx + 3 : arr], src[arr + 2 : cl]))
                    pos = cl + 3
                    continue
        pos = idx + 3
    return out


def _strip_critic_comments_linear(src: str) -> str:
    """Strictly O(N) removal of ``{>>...<<}`` CriticMarkup comments."""
    if not src or "{>>" not in src or "<<}" not in src:
        return src
    out: List[str] = []
    pos = 0
    n = len(src)
    while pos < n:
        start = src.find("{>>", pos)
        if start == -1:
            out.append(src[pos:])
            break
        end = src.find("<<}", start + 3)
        if end == -1:
            out.append(src[pos:])
            break
        out.append(src[pos:start])
        pos = end + 3
    return "".join(out)


def _strip_comment_notes_linear(src: str) -> str:
    """Strictly O(N) removal of ``[^comment:...]`` and ``<!-- comment:... -->`` annotations."""
    res = src
    if "[^comment:" in res and "]" in res:
        out_fn: List[str] = []
        pos = 0
        n = len(res)
        while pos < n:
            s = res.find("[^comment:", pos)
            if s == -1:
                out_fn.append(res[pos:])
                break
            e = res.find("]", s + 10)
            if e == -1:
                out_fn.append(res[pos:])
                break
            if e == s + 10:
                out_fn.append(res[pos : e + 1])
                pos = e + 1
                continue
            out_fn.append(res[pos:s])
            pos = e + 1
        res = "".join(out_fn)
    if "<!--" in res and "-->" in res:
        out_cm: List[str] = []
        pos = 0
        n = len(res)
        while pos < n:
            s = res.find("<!--", pos)
            if s == -1:
                out_cm.append(res[pos:])
                break
            e = res.find("-->", s + 4)
            if e == -1:
                out_cm.append(res[pos:])
                break
            inner = res[s + 4 : e]
            if inner.lstrip().startswith("comment:") and ">" not in inner:
                out_cm.append(res[pos:s])
                pos = e + 3
            else:
                out_cm.append(res[pos : s + 4])
                pos = s + 4
        res = "".join(out_cm)
    return res


def _tokenize_docx_inline_linear(text: str, *, include_footnotes: bool = False) -> List[str]:
    """
    Strictly O(N) monotonic-watermark inline tokenizer for DOCX export (both python-docx and pure OOXML paths).
    Replaces quadratic ``re.split`` on CriticMarkup, inline comments, inline math, links, and emphasis.
    """
    src = text or ""
    if not src:
        return []
    active_alts: List[str] = []
    if "%%MW_TC_" in src:
        active_alts.append(r"%%MW_TC_\d+%%")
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
    if "`" in src:
        fb = src.find("`")
        if src.find("`", fb + 1) != -1:
            active_alts.append("`")
    if "$" in src:
        fd = src.find("$")
        if src.find("$", fd + 1) != -1:
            active_alts.append(r"\$")
    if r"\(" in src and r"\)" in src:
        active_alts.append(r"\\\(")
    if "<" in src and ">" in src:
        active_alts.append("<")
    if "http://" in src or "https://" in src:
        active_alts.append("https?://")
    if "*" in src:
        fs = src.find("*")
        if src.find("*", fs + 1) != -1:
            active_alts.append(r"\*")
    if "__" in src:
        fu = src.find("__")
        if src.find("__", fu + 2) != -1:
            active_alts.append("__")
    if "~~" in src:
        ft = src.find("~~")
        if src.find("~~", ft + 2) != -1:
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
        if cached == -1:
            return -1
        if cached < start_pos:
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

        if ch == "%":
            mtc = _DOCX_TC_PLACEHOLDER_RE.match(src, idx)
            if mtc:
                matched_end = mtc.end()

        elif ch == "{":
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

        elif ch == "[":
            if idx + 1 < n and src[idx + 1] == "^":
                rb = _next_delim("]", idx + 2)
                if rb != -1:
                    inner_fn = src[idx + 2 : rb]
                    if inner_fn.startswith("comment:") and len(inner_fn[8:].lstrip()) > 0:
                        matched_end = rb + 1
                    elif include_footnotes and _DOCX_FOOTNOTE_ID_RE.fullmatch(inner_fn):
                        matched_end = rb + 1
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

        elif ch == "`":
            le = _ensure_line_end(idx + 1)
            cl = _next_delim("`", idx + 1)
            if cl != -1 and cl < le and cl > idx + 1:
                matched_end = cl + 1

        elif ch == "$":
            # Inline $...$ math (single line, not preceded by \, not $$, non-whitespace inner edges)
            if (idx == 0 or src[idx - 1] != "\\") and (idx + 1 < n and src[idx + 1] not in ("$", " ", "\t", "\n", "\r")):
                le = _ensure_line_end(idx + 1)
                j = idx + 1
                while j < le:
                    cj = src[j]
                    if cj == "\\":
                        j += 2
                        continue
                    if cj == "$":
                        if j > idx + 1 and src[j - 1] not in (" ", "\t", "\n", "\r"):
                            matched_end = j + 1
                        break
                    j += 1

        elif ch == "\\" and idx + 1 < n and src[idx + 1] == "(":
            if idx == 0 or src[idx - 1] != "\\":
                le = _ensure_line_end(idx + 2)
                cl = _next_delim(r"\)", idx + 2)
                if cl != -1 and cl < le and cl > idx + 2:
                    matched_end = cl + 2

        elif ch == "<":
            ma = _DOCX_ANGLE_AUTOLINK_RE.match(src, idx)
            if ma:
                matched_end = ma.end()

        elif ch == "h":
            mb = _DOCX_BARE_URL_RE.match(src, idx)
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


def _in_ranges(pos: int, ranges: List[Tuple[int, int]]) -> bool:
    for lo, hi in ranges:
        if lo <= pos < hi:
            return True
    return False


_MD_IMAGE_LINE_RE = re.compile(
    r'^!\[([^\]]*)\]\(\s*(?:<([^>]+)>|([^)\s]+))(?:\s+(?:"[^"]*"|\'[^\']*\'))?\s*\)$'
)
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
_DIAG_TOKEN_RE = re.compile(r"\[\[diag\s*:\s*([^|\]]+?)\s*\|\s*([^\]]+?)\s*\]\]", re.IGNORECASE)

_PAGENUM_FMT_TO_OOXML: Dict[str, Optional[str]] = {
    "roman": "lowerRoman",
    "Roman": "upperRoman",
    "arabic": "decimal",
    "alph": "lowerLetter",
    "Alph": "upperLetter",
    "none": None,
    "gobble": None,
}
_OOXML_TO_PAGENUM_FMT: Dict[str, str] = {
    "lowerRoman": "roman",
    "upperRoman": "Roman",
    "decimal": "arabic",
    "lowerLetter": "alph",
    "upperLetter": "Alph",
}


def _normalize_pagenum_fmt(raw_fmt: str) -> str:
    """Normalize a page-numbering format token while preserving `roman`/`Roman` and `alph`/`Alph` case."""
    s = (raw_fmt or "").strip()
    if s in ("roman", "Roman", "alph", "Alph"):
        return s
    low = s.lower()
    if low in ("none", "gobble"):
        return "none"
    return "arabic"


def _split_markdown_pipe_row(raw_row: str) -> List[str]:
    """Split a Markdown pipe-table row on unescaped `|` outside `[[...]]`, `{...}`, and `` `...` `` groups."""
    inner = (raw_row or "").strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|") and not inner.endswith(r"\|"):
        inner = inner[:-1]
    cells: List[str] = []
    buf: List[str] = []
    i = 0
    n = len(inner)
    bracket_depth = 0
    brace_depth = 0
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
                bracket_depth += 1
                buf.append(ch)
            elif ch == "]":
                bracket_depth = max(0, bracket_depth - 1)
                buf.append(ch)
            elif ch == "{":
                brace_depth += 1
                buf.append(ch)
            elif ch == "}":
                brace_depth = max(0, brace_depth - 1)
                buf.append(ch)
            elif ch == "|" and bracket_depth == 0 and brace_depth == 0:
                cells.append("".join(buf).strip())
                buf = []
            else:
                buf.append(ch)
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _extract_balanced_pair(text: str, start_idx: int, open_ch: str = "{", close_ch: str = "}") -> Tuple[Optional[str], int]:
    """Extract balanced delimited argument starting at `start_idx`."""
    n = len(text)
    if start_idx >= n or text[start_idx] != open_ch:
        return None, start_idx
    depth = 0
    i = start_idx
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start_idx + 1 : i], i + 1
        i += 1
    return None, start_idx


def _parse_diag_cell(cell_text: str) -> Tuple[Optional[Tuple[str, str]], str]:
    """Parse `\\diagbox[...]{Row}{Col}` or `[[diag:Row|Col]]` into `((row, col), formatted_text)`."""
    raw = (cell_text or "").strip()
    m_tok = _DIAG_TOKEN_RE.search(raw)
    if m_tok:
        row_lbl = m_tok.group(1).strip()
        col_lbl = m_tok.group(2).strip()
        formatted = f"{col_lbl} / {row_lbl}"
        replaced = (raw[: m_tok.start()] + formatted + raw[m_tok.end() :]).strip()
        return (row_lbl, col_lbl), replaced

    m_db = re.search(r"\\diagbox(?![a-zA-Z])", raw)
    if m_db:
        cur = m_db.end()
        n = len(raw)
        while cur < n and raw[cur].isspace():
            cur += 1
        if cur < n and raw[cur] == "[":
            _, cur = _extract_balanced_pair(raw, cur, "[", "]")
            while cur < n and raw[cur].isspace():
                cur += 1
        row_arg, p1 = _extract_balanced_pair(raw, cur, "{", "}")
        if row_arg is not None:
            cur = p1
            while cur < n and raw[cur].isspace():
                cur += 1
            col_arg, p2 = _extract_balanced_pair(raw, cur, "{", "}")
            if col_arg is not None:
                row_lbl = row_arg.strip()
                col_lbl = col_arg.strip()
                formatted = f"{col_lbl} / {row_lbl}"
                replaced = (raw[: m_db.start()] + formatted + raw[p2:]).strip()
                return (row_lbl, col_lbl), replaced
    return None, cell_text
_MERMAID_CAPTION_COMMENT_RE = re.compile(
    r"^<!--\s*(?:caption|figure)\s*:\s*(.+?)\s*-->$",
    re.IGNORECASE,
)
_ITALIC_FIGURE_CAPTION_RE = re.compile(
    r"^[*_]\s*((?:Figure|Fig\.?)\s+[^*_]+?)\s*[*_]$",
    re.IGNORECASE,
)
_SUPPORTED_LOCAL_IMAGE_EXTS = frozenset({".svg", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"})
_REMOTE_URI_PREFIXES = ("http://", "https://", "ftp://", "data:", "file://", "mailto:")


def _is_within_root(candidate_path: str, root_dir: str) -> bool:
    """Return True iff `candidate_path` resolves (following symlinks) inside `root_dir`."""
    if not candidate_path or not root_dir or "\x00" in candidate_path:
        return False
    try:
        real_root = os.path.realpath(os.path.abspath(root_dir))
        real_cand = os.path.realpath(os.path.abspath(candidate_path))
        return os.path.commonpath([real_root, real_cand]) == real_root
    except (ValueError, OSError) as exc:
        log_suppressed(_logger, f"DOCX image path containment check failed for {candidate_path!r}", exc)
        return False


def _fit_docx_image_dimensions_in(
    img_path: str,
    max_w_in: float = 6.0,
    max_h_in: float = 7.5,
) -> Tuple[float, float]:
    """Compute aspect-preserving `(width_in, height_in)` within page margins."""
    try:
        from PIL import Image

        with Image.open(img_path) as im:
            w_px, h_px = im.size
            if w_px > 0 and h_px > 0:
                aspect = h_px / float(w_px)
                target_w = max_w_in
                target_h = target_w * aspect
                if target_h > max_h_in:
                    target_h = max_h_in
                    target_w = target_h / aspect
                return max(0.5, target_w), max(0.5, target_h)
    except Exception as exc:
        log_suppressed(_logger, f"Failed reading image dimensions for {img_path!r}; using default width", exc)
    return max_w_in, round(max_w_in * 0.6, 4)


class DocxEngine:
    @staticmethod
    def is_available() -> bool:
        """Returns True if third-party python-docx is installed."""
        try:
            import docx
            return True
        except ImportError:
            return False

    _W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    _M_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
    _R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    _MONO_FONTS = frozenset({
        "consolas", "courier", "courier new", "menlo", "monaco",
        "dejavu sans mono", "liberation mono", "fira code", "source code pro",
        "jetbrains mono", "ibm plex mono", "cascadia mono", "inconsolata",
    })

    MAX_DOCX_FILES = 2_000
    MAX_DOCX_MEMBER_BYTES = 50 * 1024 * 1024     # 50 MB per single XML/media member
    MAX_DOCX_TOTAL_BYTES = 100 * 1024 * 1024     # 100 MB cumulative archive ceiling
    MAX_DOCX_COMPRESSION_RATIO = 100.0

    @classmethod
    def _validate_docx_archive(cls, zf: zipfile.ZipFile) -> None:
        """Enforce Zip-Slip, symlink, entry-count, declared-size, and compression-ratio limits on a `.docx` archive."""
        infos = zf.infolist()
        if len(infos) > cls.MAX_DOCX_FILES:
            raise ValueError(
                f"DOCX archive contains too many entries ({len(infos)} > {cls.MAX_DOCX_FILES})."
            )
        total_claimed = 0
        seen_names: Set[str] = set()
        seen_raw: Set[str] = set()
        for info in infos:
            raw_name = info.filename
            if "\x00" in raw_name:
                raise ValueError(f"Unsafe NUL byte in DOCX archive member: {raw_name!r}")
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError(f"Unsafe symlink entry in DOCX archive: {raw_name!r}")
            norm_slashes = raw_name.replace("\\", "/")
            if norm_slashes.startswith("/") or re.match(r"^[A-Za-z]:", norm_slashes):
                raise ValueError(f"Zip-Slip blocked (absolute archive path): {raw_name!r}")
            segments = [seg for seg in norm_slashes.split("/") if seg]
            if ".." in segments or (segments and posixpath.normpath("/".join(segments)).startswith("..")):
                raise ValueError(f"Zip-Slip blocked (parent traversal path): {raw_name!r}")
            if norm_slashes in seen_raw:
                raise ValueError(f"Duplicate ZIP member entry blocked in DOCX archive: {raw_name!r}")
            seen_raw.add(norm_slashes)
            if not info.is_dir():
                norm_key = posixpath.normpath(norm_slashes).lower()
                if norm_key in seen_names:
                    raise ValueError(f"Duplicate ZIP member entry blocked in DOCX archive: {raw_name!r}")
                seen_names.add(norm_key)
            if info.file_size > cls.MAX_DOCX_MEMBER_BYTES:
                raise ValueError(
                    f"DOCX member {raw_name!r} exceeds safe member limit ({info.file_size} bytes)."
                )
            total_claimed += max(0, info.file_size)
            if total_claimed > cls.MAX_DOCX_TOTAL_BYTES:
                raise ValueError(
                    f"DOCX archive uncompressed size exceeds safe total limit ({cls.MAX_DOCX_TOTAL_BYTES} bytes)."
                )
            if info.file_size > 256 * 1024 and info.compress_size > 0:
                ratio = info.file_size / float(info.compress_size)
                if ratio > cls.MAX_DOCX_COMPRESSION_RATIO:
                    raise ValueError(
                        f"Zip-Bomb suspected in DOCX member {raw_name!r} (compression ratio {ratio:.1f}x)."
                    )

    @classmethod
    def _preflight_validate_docx_file(cls, filepath: str) -> None:
        """Pre-flight validate `.docx` archive safety (streaming size/ratio + XXE/DTD across ALL XML/rels) BEFORE loading python-docx."""
        if not filepath or not os.path.exists(filepath):
            raise FileNotFoundError(f"DOCX file not found: {filepath}")
        try:
            zf_ctx = zipfile.ZipFile(filepath, "r")
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Corrupt or unreadable DOCX archive {os.path.basename(filepath)!r}: {exc}") from exc
        with zf_ctx as zf:
            try:
                cls._validate_docx_archive(zf)
                names = set(zf.namelist())
                if "word/document.xml" not in names:
                    raise ValueError("Invalid DOCX format: word/document.xml missing")
                budget = [0]
                # Stream-check EVERY .xml and .rels member to defeat spoofed-header Zip-Bombs and XXE/Billion-Laughs
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    if info.filename.lower().endswith((".xml", ".rels")):
                        cls._read_zip_member_bounded(zf, info.filename, total_budget=budget)
            except UnicodeDecodeError as exc:
                raise ValueError(f"Corrupt or unreadable DOCX archive {os.path.basename(filepath)!r}: {exc}") from exc
            except ValueError:
                raise
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError) as exc:
                raise ValueError(f"Corrupt or unreadable DOCX archive {os.path.basename(filepath)!r}: {exc}") from exc

    @classmethod
    def _verify_docx_bytes(cls, payload: bytes) -> None:
        """Verify generated `.docx` ZIP CRC integrity and XML well-formedness BEFORE replacing target file on disk."""
        with zipfile.ZipFile(io.BytesIO(payload), "r") as check_zf:
            bad = check_zf.testzip()
            if bad is not None:
                raise ValueError(f"Generated DOCX failed ZIP integrity check on member: {bad}")
            names = set(check_zf.namelist())
            for req in ("[Content_Types].xml", "_rels/.rels", "word/document.xml"):
                if req not in names:
                    raise ValueError(f"Generated DOCX missing required part: {req}")
            for member in check_zf.namelist():
                if member.lower().endswith((".xml", ".rels")):
                    try:
                        ET.fromstring(check_zf.read(member))
                    except ET.ParseError as exc:
                        raise ValueError(
                            f"Generated DOCX contains malformed XML in {member!r}: {exc}"
                        ) from exc

    @classmethod
    def _read_zip_member_bounded(
        cls,
        zf: zipfile.ZipFile,
        member: str,
        max_bytes: int = 50 * 1024 * 1024,
        total_budget: Optional[List[int]] = None,
    ) -> bytes:
        """Stream-reads a ZIP member with hard per-member, cumulative, and compression-ratio ceilings."""
        info = zf.getinfo(member)
        if info.file_size > max_bytes:
            raise ValueError(f"Archive member {member} exceeds safe size limit.")
        chunks: List[bytes] = []
        total = 0
        try:
            with zf.open(info, "r") as stream:
                while True:
                    buf = stream.read(65536)
                    if not buf:
                        break
                    total += len(buf)
                    if total > max_bytes:
                        raise ValueError(f"Archive member {member} exceeded streaming size limit ({max_bytes} bytes).")
                    if total_budget is not None:
                        total_budget[0] += len(buf)
                        if total_budget[0] > cls.MAX_DOCX_TOTAL_BYTES:
                            raise ValueError(
                                f"DOCX archive exceeded cumulative decompression limit ({cls.MAX_DOCX_TOTAL_BYTES} bytes)."
                            )
                    if total > 256 * 1024 and info.compress_size > 0:
                        if (total / float(info.compress_size)) > cls.MAX_DOCX_COMPRESSION_RATIO:
                            raise ValueError(
                                f"Zip-Bomb suspected during streaming read of DOCX member {member!r}."
                            )
                    chunks.append(buf)
        except UnicodeDecodeError as exc:
            raise ValueError(f"Corrupt or unreadable DOCX archive member {member!r}: {exc}") from exc
        except ValueError:
            raise
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError) as exc:
            raise ValueError(f"Corrupt or unreadable DOCX archive member {member!r}: {exc}") from exc
        data = b"".join(chunks)
        if member.lower().endswith((".xml", ".rels")):
            _assert_no_xml_xxe(data, member)
        return data

    @classmethod
    def _ooxml_flag_enabled(cls, rpr, tag_local: str) -> bool:
        if rpr is None:
            return False
        el = rpr.find(f"{cls._W_NS}{tag_local}")
        if el is None:
            return False
        val = (el.get(f"{cls._W_NS}val") or "").strip().lower()
        return val not in ("0", "false", "off")

    @classmethod
    def _ooxml_run_is_code(cls, rpr) -> bool:
        if rpr is None:
            return False
        shd = rpr.find(f"{cls._W_NS}shd")
        if shd is not None and (shd.get(f"{cls._W_NS}fill") or "").strip().upper() == "F1F5F9":
            return True
        rfonts = rpr.find(f"{cls._W_NS}rFonts")
        if rfonts is not None:
            for attr in ("ascii", "hAnsi", "cs"):
                fname = (rfonts.get(f"{cls._W_NS}{attr}") or "").strip().lower()
                if fname in cls._MONO_FONTS:
                    return True
        return False

    @classmethod
    def _extract_run_raw_text(cls, r_elem) -> str:
        w = cls._W_NS
        parts: List[str] = []
        for sub in r_elem:
            if sub.tag == f"{w}t" and sub.text:
                parts.append(sub.text)
            elif sub.tag in (f"{w}br", f"{w}cr"):
                parts.append("\n")
            elif sub.tag == f"{w}tab":
                parts.append("\t")
        return "".join(parts)

    @classmethod
    def _extract_del_raw_text(cls, del_elem) -> str:
        w = cls._W_NS
        parts: List[str] = []
        for sub in del_elem.iter():
            if sub.tag == f"{w}delText" and sub.text:
                parts.append(sub.text)
            elif sub.tag in (f"{w}br", f"{w}cr"):
                parts.append("\n")
            elif sub.tag == f"{w}tab":
                parts.append("\t")
        if not parts:
            for sub in del_elem.iter(f"{w}t"):
                if sub.text:
                    parts.append(sub.text)
        return "".join(parts)

    @classmethod
    def _load_comments_map_from_docx(cls, filepath: str) -> Dict[str, Dict[str, Any]]:
        """Read `word/comments.xml` (if present) into `{id: {id, author, initials, date, text}}`."""
        comments_map: Dict[str, Dict[str, Any]] = {}
        if not filepath or not os.path.exists(filepath):
            return comments_map
        w_uri = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        w_ns = f"{{{w_uri}}}"
        ns = {"w": w_uri}
        try:
            with zipfile.ZipFile(filepath, "r") as zf:
                if "word/comments.xml" not in zf.namelist():
                    return comments_map
                c_root = ET.fromstring(cls._read_zip_member_bounded(zf, "word/comments.xml"))
            for c_elem in c_root.findall("w:comment", ns):
                cid = c_elem.get(f"{w_ns}id", "")
                c_text = "".join(t.text for t in c_elem.findall(".//w:t", ns) if t.text).strip()
                if cid != "":
                    comments_map[cid] = {
                        "id": cid,
                        "author": c_elem.get(f"{w_ns}author", ""),
                        "initials": c_elem.get(f"{w_ns}initials", ""),
                        "date": c_elem.get(f"{w_ns}date", ""),
                        "text": c_text,
                    }
        except Exception as exc:
            log_suppressed(_logger, f"Could not load word/comments.xml from {filepath!r}", exc)
        return comments_map

    @classmethod
    def _load_hyperlinks_map_from_docx(cls, filepath: str) -> Dict[str, str]:
        """Parse `word/_rels/document.xml.rels` into `{rId: safe_target}` for hyperlink relationships."""
        links_map: Dict[str, str] = {}
        if not filepath or not os.path.exists(filepath):
            return links_map
        try:
            with zipfile.ZipFile(filepath, "r") as zf:
                if "word/_rels/document.xml.rels" not in zf.namelist():
                    return links_map
                rels_root = ET.fromstring(cls._read_zip_member_bounded(zf, "word/_rels/document.xml.rels"))
            for rel in rels_root:
                if not rel.tag.endswith("Relationship"):
                    continue
                rtype = (rel.get("Type") or "").strip()
                if rtype != _HYPERLINK_REL_TYPE and not rtype.endswith("/hyperlink"):
                    continue
                rid = (rel.get("Id") or "").strip()
                raw_target = (rel.get("Target") or "").strip()
                if not rid or not raw_target:
                    continue
                kind, norm_target = _classify_markdown_link_target(raw_target)
                if kind == "external":
                    links_map[rid] = norm_target
                elif kind == "internal":
                    links_map[rid] = f"#{norm_target}"
        except Exception as exc:
            log_suppressed(_logger, f"Could not load hyperlink relationships from {filepath!r}", exc)
        return links_map

    @classmethod
    def _iter_paragraph_runs(cls, p_elem):
        """Yields active <w:r> elements inside <w:p> (including <w:ins>/<w:hyperlink>, skipping <w:del>)."""
        w = cls._W_NS
        for sub in p_elem:
            if sub.tag == f"{w}r":
                yield sub
            elif sub.tag in (f"{w}ins", f"{w}hyperlink", f"{w}smartTag", f"{w}sdt"):
                for r in sub.iter(f"{w}r"):
                    yield r

    @classmethod
    def _extract_markdown_from_ooxml_paragraph(
        cls,
        p_elem,
        *,
        is_heading: bool = False,
        preserve_redlines: bool = True,
        comments_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
        hyperlinks_by_id: Optional[Dict[str, str]] = None,
    ) -> str:
        """Extracts Markdown preserving bold/italic/strike/code, hyperlinks, `<w:ins>`/`<w:del>` redlines, and inline comments."""
        w = cls._W_NS
        # Pre-scan which comment IDs have an explicit <w:commentReference> inside this paragraph
        explicit_ref_cids = {
            cr.get(f"{w}id")
            for cr in p_elem.iter(f"{w}commentReference")
            if cr.get(f"{w}id") is not None
        }
        emitted_cids = set()

        # Stream entries: ("styled", style_key, text) | ("raw", None, literal_markdown)
        stream: List[Tuple[str, Any, str]] = []

        def _append_run(r_elem) -> None:
            txt = cls._extract_run_raw_text(r_elem)
            if txt:
                rpr = r_elem.find(f"{w}rPr")
                is_code = cls._ooxml_run_is_code(rpr)
                if is_heading or is_code:
                    is_bold = False
                    is_italic = False
                    is_strike = False
                else:
                    is_bold = cls._ooxml_flag_enabled(rpr, "b")
                    is_italic = cls._ooxml_flag_enabled(rpr, "i")
                    is_strike = cls._ooxml_flag_enabled(rpr, "strike")
                style_key = (is_code, is_bold, is_italic, is_strike)
                if stream and stream[-1][0] == "styled" and stream[-1][1] == style_key:
                    stream[-1] = ("styled", style_key, stream[-1][2] + txt)
                else:
                    stream.append(("styled", style_key, txt))

            if preserve_redlines and comments_by_id:
                for cref in r_elem.findall(f"{w}commentReference"):
                    cid = cref.get(f"{w}id")
                    if cid is not None and cid in comments_by_id and cid not in emitted_cids:
                        emitted_cids.add(cid)
                        c_info = comments_by_id[cid]
                        c_auth = (c_info.get("author") or "").strip()
                        c_txt = (c_info.get("text") or "").strip()
                        if c_txt:
                            annot = f"{{>>{c_auth}: {c_txt}<<}}" if c_auth else f"{{>>{c_txt}<<}}"
                            stream.append(("raw", None, annot))

        def _walk_children(parent) -> None:
            m_ns = cls._M_NS
            for sub in parent:
                tag = sub.tag
                if tag == f"{m_ns}oMathPara":
                    if omml_to_latex is not None:
                        tex = omml_to_latex(sub).strip()
                        if tex:
                            stream.append(("raw", None, f"$${tex}$$"))
                elif tag == f"{m_ns}oMath":
                    if omml_to_latex is not None:
                        tex = omml_to_latex(sub).strip()
                        if tex:
                            stream.append(("raw", None, f"${tex}$"))
                elif tag == f"{w}r":
                    _append_run(sub)
                elif tag == f"{w}ins":
                    if preserve_redlines:
                        ins_txt = "".join(cls._extract_run_raw_text(r) for r in sub.iter(f"{w}r"))
                        if ins_txt:
                            stream.append(("raw", None, f"{{++{ins_txt}++}}"))
                        if comments_by_id:
                            for cref in sub.iter(f"{w}commentReference"):
                                cid = cref.get(f"{w}id")
                                if cid is not None and cid in comments_by_id and cid not in emitted_cids:
                                    emitted_cids.add(cid)
                                    c_info = comments_by_id[cid]
                                    c_auth = (c_info.get("author") or "").strip()
                                    c_txt = (c_info.get("text") or "").strip()
                                    if c_txt:
                                        annot = f"{{>>{c_auth}: {c_txt}<<}}" if c_auth else f"{{>>{c_txt}<<}}"
                                        stream.append(("raw", None, annot))
                    else:
                        for r in sub.iter(f"{w}r"):
                            _append_run(r)
                elif tag == f"{w}del":
                    if preserve_redlines:
                        del_txt = cls._extract_del_raw_text(sub)
                        if del_txt:
                            stream.append(("raw", None, f"{{--{del_txt}--}}"))
                elif tag == f"{w}commentRangeEnd":
                    if preserve_redlines and comments_by_id:
                        cid = sub.get(f"{w}id")
                        if (
                            cid is not None
                            and cid in comments_by_id
                            and cid not in emitted_cids
                            and cid not in explicit_ref_cids
                        ):
                            emitted_cids.add(cid)
                            c_info = comments_by_id[cid]
                            c_auth = (c_info.get("author") or "").strip()
                            c_txt = (c_info.get("text") or "").strip()
                            if c_txt:
                                annot = f"{{>>{c_auth}: {c_txt}<<}}" if c_auth else f"{{>>{c_txt}<<}}"
                                stream.append(("raw", None, annot))
                elif tag == f"{w}hyperlink":
                    rid = (sub.get(f"{cls._R_NS}id") or "").strip()
                    w_anchor = (sub.get(f"{w}anchor") or "").strip()
                    inner_raw = "".join(cls._extract_run_raw_text(r) for r in sub.iter(f"{w}r"))
                    inner_md = cls._extract_markdown_from_ooxml_paragraph(
                        sub,
                        is_heading=is_heading,
                        preserve_redlines=preserve_redlines,
                        comments_by_id=comments_by_id,
                        hyperlinks_by_id=hyperlinks_by_id,
                    )
                    lead_ws = inner_raw[: len(inner_raw) - len(inner_raw.lstrip(" \t"))] if inner_raw else ""
                    trail_ws = inner_raw[len(inner_raw.rstrip(" \t")) :] if inner_raw else ""
                    if not inner_md:
                        continue
                    resolved_md: Optional[str] = None
                    if rid:
                        if hyperlinks_by_id and rid in hyperlinks_by_id:
                            cand_target = hyperlinks_by_id[rid]
                            if w_anchor and "#" not in cand_target:
                                cand_target = f"{cand_target}#{w_anchor.lstrip('#')}"
                            kind, norm_target = _classify_markdown_link_target(cand_target)
                            if kind == "external":
                                resolved_md = f"[{inner_md}]({norm_target})"
                            elif kind == "internal":
                                resolved_md = f"[{inner_md}](#{norm_target})"
                    elif w_anchor:
                        kind, norm_anc = _classify_markdown_link_target(f"#{w_anchor.lstrip('#')}")
                        if kind == "internal":
                            resolved_md = f"[{inner_md}](#{norm_anc})"
                    stream.append(("raw", None, f"{lead_ws}{resolved_md if resolved_md is not None else inner_md}{trail_ws}"))
                elif tag in (f"{w}smartTag", f"{w}sdt"):
                    _walk_children(sub)
                elif tag == f"{w}sdtContent":
                    _walk_children(sub)

        _walk_children(p_elem)

        out: List[str] = []
        for kind, style_key, seg in stream:
            if kind == "raw":
                out.append(seg)
                continue
            is_code, is_bold, is_italic, is_strike = style_key
            if is_code:
                if "`" in seg:
                    out.append(f"`` {seg} ``")
                else:
                    out.append(f"`{seg}`")
                continue
            if not (is_bold or is_italic or is_strike):
                out.append(seg)
                continue
            # Preserve leading/trailing whitespace outside emphasis delimiters for valid Markdown
            lead = len(seg) - len(seg.lstrip(" \t"))
            trail = len(seg) - len(seg.rstrip(" \t"))
            core = seg[lead : len(seg) - trail if trail else len(seg)]
            if not core:
                out.append(seg)
                continue
            prefix = seg[:lead]
            suffix = seg[len(seg) - trail :] if trail else ""
            formatted = core
            if is_bold and is_italic:
                formatted = f"***{formatted}***"
            elif is_bold:
                formatted = f"**{formatted}**"
            elif is_italic:
                formatted = f"*{formatted}*"
            if is_strike:
                formatted = f"~~{formatted}~~"
            out.append(f"{prefix}{formatted}{suffix}")

        return "".join(out).strip()

    @classmethod
    def _extract_code_block_from_ooxml_table(cls, tbl_elem) -> Optional[str]:
        """
        Detects Multi-Writer's 1x1 shaded syntax-highlighted code box tables and
        restores them as fenced Markdown code blocks instead of flattened 1-cell pipe tables.
        """
        w = cls._W_NS
        rows = tbl_elem.findall(f"./{w}tr")
        if len(rows) != 1:
            return None
        cells = rows[0].findall(f"./{w}tc")
        if len(cells) != 1:
            return None
        tc = cells[0]
        tc_pr = tc.find(f"{w}tcPr")
        if tc_pr is None:
            return None

        shd = tc_pr.find(f"{w}shd")
        fill = (shd.get(f"{w}fill") or "").strip().upper() if shd is not None else ""
        left_b = tc_pr.find(f"{w}tcBorders/{w}left")
        left_col = (left_b.get(f"{w}color") or "").strip().upper() if left_b is not None else ""

        paras = tc.findall(f"./{w}p")
        if not paras:
            return None

        # Check whether all non-empty text runs inside the cell are monospace
        non_empty_runs = 0
        mono_runs = 0
        for p_el in paras:
            for r in cls._iter_paragraph_runs(p_el):
                if cls._extract_run_raw_text(r):
                    non_empty_runs += 1
                    rpr = r.find(f"{w}rPr")
                    if cls._ooxml_run_is_code(rpr):
                        mono_runs += 1

        is_code_box = (fill == "F1F5F9" and left_col == "0284C7") or (
            fill == "F1F5F9" and non_empty_runs > 0 and mono_runs == non_empty_runs
        )
        if not is_code_box:
            return None

        para_texts: List[str] = []
        for p_el in paras:
            para_texts.append("".join(cls._extract_run_raw_text(r) for r in cls._iter_paragraph_runs(p_el)))

        lang = ""
        code_paras = para_texts
        if len(paras) >= 2:
            first_txt = para_texts[0].strip()
            first_runs = list(cls._iter_paragraph_runs(paras[0]))
            is_badge_style = False
            for r in first_runs:
                rpr = r.find(f"{w}rPr")
                if rpr is not None:
                    col_el = rpr.find(f"{w}color")
                    sz_el = rpr.find(f"{w}sz")
                    col_val = (col_el.get(f"{w}val") or "").strip().upper() if col_el is not None else ""
                    sz_val = int(sz_el.get(f"{w}val") or "99") if (sz_el is not None and (sz_el.get(f"{w}val") or "").isdigit()) else 99
                    if col_val == "0284C7" or sz_val <= 16:
                        is_badge_style = True
                        break
            if first_txt and "\n" not in first_txt and len(first_txt) <= 24 and is_badge_style:
                norm = normalize_language(first_txt)
                lang = "" if norm == "plain" else norm
                if not lang and first_txt.lower() not in ("plain", "text", "txt", "none"):
                    lang = first_txt.lower()
                code_paras = para_texts[1:]

        code_body = "\n".join(code_paras)
        return f"\n```{lang}\n{code_body}\n```\n"

    @classmethod
    def _extract_equation_from_ooxml_table(cls, tbl_elem) -> Optional[str]:
        """Detect a 1x2 borderless equation layout table (OMML + right-aligned number) and restore LaTeX."""
        if omml_to_latex is None:
            return None
        w = cls._W_NS
        m_ns = cls._M_NS
        rows = tbl_elem.findall(f"./{w}tr")
        if len(rows) != 1:
            return None
        cells = rows[0].findall(f"./{w}tc")
        if len(cells) != 2:
            return None

        # Reject bordered data tables: equation containers are borderless (or omit tblBorders)
        tbl_pr = tbl_elem.find(f"{w}tblPr")
        tbl_borders = tbl_pr.find(f"{w}tblBorders") if tbl_pr is not None else None
        if tbl_borders is not None:
            for b in tbl_borders:
                val = (b.get(f"{w}val") or "").strip().lower()
                if val not in ("", "none", "nil"):
                    return None

        c_eq, c_num = cells[0], cells[1]
        om_paras = c_eq.findall(f".//{m_ns}oMathPara")
        om_nodes = om_paras if om_paras else c_eq.findall(f".//{m_ns}oMath")
        if not om_nodes:
            return None
        if c_num.findall(f".//{m_ns}oMath") or c_num.findall(f".//{m_ns}oMathPara"):
            return None

        # Left cell must contain only OMML math (no non-whitespace plain prose runs outside math)
        def _has_non_math_text(el) -> bool:
            for ch in el:
                if ch.tag in (f"{m_ns}oMath", f"{m_ns}oMathPara", f"{w}pPr", f"{w}rPr", f"{w}tcPr"):
                    continue
                if ch.tag == f"{w}t" and ch.text and ch.text.strip():
                    return True
                if _has_non_math_text(ch):
                    return True
            return False

        if _has_non_math_text(c_eq):
            return None

        raw_labels = [
            "".join(t.text or "" for t in p_el.findall(f".//{w}t")).strip()
            for p_el in c_num.findall(f"./{w}p")
        ]

        def _fmt_tag_cmd(lbl: str) -> str:
            s = (lbl or "").strip()
            if not s:
                return ""
            if s.startswith("(") and s.endswith(")") and len(s) > 2:
                return rf"\tag{{{s[1:-1].strip()}}}"
            return rf"\tag*{{{s}}}"

        blocks_out: List[str] = []
        for idx_o, om_el in enumerate(om_nodes):
            eq_rows = omml_eqarr_rows_to_latex(om_el) if omml_eqarr_rows_to_latex is not None else None
            if eq_rows is not None:
                if idx_o == 0 and len(raw_labels) == len(eq_rows) and any(raw_labels):
                    tagged_rows: List[str] = []
                    for row_tex, lbl in zip(eq_rows, raw_labels):
                        if lbl:
                            tagged_rows.append(f"{row_tex} {_fmt_tag_cmd(lbl)}")
                        elif len(eq_rows) > 1:
                            tagged_rows.append(rf"{row_tex} \nonumber")
                        else:
                            tagged_rows.append(row_tex)
                    body = r"\begin{aligned} " + r" \\ ".join(tagged_rows) + r" \end{aligned}"
                    blocks_out.append(f"\n$${body}$$\n")
                else:
                    body = r"\begin{aligned} " + r" \\ ".join(eq_rows) + r" \end{aligned}"
                    first_lbl = next((lb for lb in raw_labels if lb), "") if idx_o == 0 else ""
                    if first_lbl:
                        blocks_out.append(f"\n$${body} {_fmt_tag_cmd(first_lbl)}$$\n")
                    else:
                        blocks_out.append(f"\n$${body}$$\n")
            else:
                tex = omml_to_latex(om_el).strip()
                if not tex:
                    continue
                first_lbl = next((lb for lb in raw_labels if lb), "") if idx_o == 0 else ""
                if first_lbl:
                    blocks_out.append(f"\n$${tex} {_fmt_tag_cmd(first_lbl)}$$\n")
                else:
                    blocks_out.append(f"\n$${tex}$$\n")

        return "".join(blocks_out) if blocks_out else None

    @classmethod
    def _sectpr_orientation(cls, sect_pr) -> str:
        """Return 'landscape' if `<w:sectPr><w:pgSz>` specifies landscape geometry, else 'portrait'."""
        if sect_pr is None:
            return "portrait"
        w = cls._W_NS
        pg_sz = sect_pr.find(f"{w}pgSz")
        if pg_sz is None:
            return "portrait"
        orient = (pg_sz.get(f"{w}orient") or "").strip().lower()
        if orient == "landscape":
            return "landscape"
        if orient == "portrait":
            return "portrait"
        try:
            w_val = int(pg_sz.get(f"{w}w") or 0)
            h_val = int(pg_sz.get(f"{w}h") or 0)
            if w_val > 0 and h_val > 0 and w_val > h_val:
                return "landscape"
        except ValueError as exc:
            log_suppressed(_logger, "Ignored non-integer pgSz dimensions in sectPr", exc)
        return "portrait"

    @classmethod
    def _sectpr_metadata(cls, sect_pr) -> Dict[str, Any]:
        """Extract orientation, `<w:pgNumType>` format/start, and `<w:titlePg/>` from a `<w:sectPr>`."""
        w = cls._W_NS
        meta: Dict[str, Any] = {
            "orientation": cls._sectpr_orientation(sect_pr),
            "pg_num_fmt": None,
            "pg_num_start": None,
            "title_pg": False,
        }
        if sect_pr is None:
            return meta
        pg_num = sect_pr.find(f"{w}pgNumType")
        if pg_num is not None:
            raw_fmt = (pg_num.get(f"{w}fmt") or "").strip()
            if raw_fmt in _OOXML_TO_PAGENUM_FMT:
                meta["pg_num_fmt"] = _OOXML_TO_PAGENUM_FMT[raw_fmt]
            raw_start = (pg_num.get(f"{w}start") or "").strip()
            if raw_start.isdigit():
                meta["pg_num_start"] = int(raw_start)
        if sect_pr.find(f"{w}titlePg") is not None:
            meta["title_pg"] = True
        return meta

    @classmethod
    def _partition_body_by_sections_rich(cls, body_elem) -> List[Tuple[Dict[str, Any], List[Any]]]:
        """Partition `<w:body>` children into `[(section_meta_dict, [elements...]), ...]`."""
        w = cls._W_NS
        sections: List[Tuple[Dict[str, Any], List[Any]]] = []
        current_elems: List[Any] = []
        final_sect_pr = None

        for child in body_elem:
            if child.tag == f"{w}sectPr":
                final_sect_pr = child
                continue
            current_elems.append(child)
            if child.tag == f"{w}p":
                p_pr = child.find(f"{w}pPr")
                sect_pr = p_pr.find(f"{w}sectPr") if p_pr is not None else None
                if sect_pr is not None:
                    sections.append((cls._sectpr_metadata(sect_pr), current_elems))
                    current_elems = []

        if current_elems or not sections:
            sections.append((cls._sectpr_metadata(final_sect_pr), current_elems))
        return sections

    @classmethod
    def _partition_body_by_sections(cls, body_elem) -> List[Tuple[str, List[Any]]]:
        """Partition `<w:body>` children into `[(orientation, [elements...]), ...]`.

        In ISO/IEC 29500 WordprocessingML, a paragraph whose `<w:pPr>` holds a
        `<w:sectPr>` terminates the section that ends AT that paragraph (so that
        `<w:sectPr>` defines the page orientation of the preceding section). The
        trailing direct `<w:body>/<w:sectPr>` defines the final section.
        """
        return [
            (meta["orientation"], elems)
            for meta, elems in cls._partition_body_by_sections_rich(body_elem)
        ]

    @classmethod
    def _paragraph_has_sectpr(cls, p_elem) -> bool:
        w = cls._W_NS
        p_pr = p_elem.find(f"{w}pPr")
        return p_pr is not None and p_pr.find(f"{w}sectPr") is not None

    @classmethod
    def _extract_mermaid_caption(
        cls,
        mermaid_code: str,
        fig_num: int,
        explicit_caption: Optional[str] = None,
    ) -> str:
        """Resolve a figure caption for a Mermaid block, defaulting to `Figure N: Mermaid diagram`."""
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

    @classmethod
    def _render_mermaid_to_svg_and_png(
        cls,
        mermaid_code: str,
        tmp_dir: str,
        idx: int,
        theme: str = "light",
    ) -> Tuple[Optional[str], Optional[str]]:
        """Render a fenced Mermaid block into temporary `.svg` and 600-DPI `.png` fallback files."""
        try:
            from .mermaid_renderer import MermaidRenderer
            from multiwriter.docx_engine.svg_vector import rasterize_svg_to_png

            svg_xml = MermaidRenderer.render_svg(mermaid_code, theme=theme)
            if not svg_xml or "<svg" not in svg_xml:
                return None, None
            svg_path = os.path.join(tmp_dir, f"mermaid_{idx:02d}.svg")
            png_path = os.path.join(tmp_dir, f"mermaid_{idx:02d}.png")
            with open(svg_path, "w", encoding="utf-8") as fh_s:
                fh_s.write(svg_xml)

            png_ready = False
            try:
                rendered_png = MermaidRenderer.svg_to_png(svg_path, png_path, dpi=600)
                if rendered_png and os.path.isfile(rendered_png) and os.path.getsize(rendered_png) >= 64:
                    png_ready = True
            except Exception as exc:
                log_suppressed(_logger, f"MermaidRenderer.svg_to_png failed for diagram {idx}; trying svg_vector", exc)

            if not png_ready:
                if rasterize_svg_to_png(svg_path, png_path, dpi=600) and os.path.isfile(png_path):
                    png_ready = True

            if png_ready and os.path.isfile(svg_path):
                return svg_path, png_path
            return None, None
        except Exception as exc:
            log_suppressed(_logger, f"Mermaid SVG/PNG rendering failed for DOCX diagram {idx}", exc)
            return None, None

    # -------------------------------------------------------------------------
    # 1. Document Import (.docx & .odt)
    # -------------------------------------------------------------------------
    @classmethod
    def import_docx(cls, filepath: str, *, preserve_redlines: bool = True) -> str:
        """Reads a .docx file and returns formatted Markdown preserving inline runs, hyperlinks, Track Changes redlines, comments, code blocks, and Portrait <-> Landscape section breaks."""
        # Security pre-flight BEFORE python-docx touches the archive (defeats ZIP bombs & Zip-Slip)
        cls._preflight_validate_docx_file(filepath)
        comments_by_id = cls._load_comments_map_from_docx(filepath) if preserve_redlines else None
        hyperlinks_by_id = cls._load_hyperlinks_map_from_docx(filepath)
        if cls.is_available():
            try:
                import docx
                from docx.text.paragraph import Paragraph
                doc = docx.Document(filepath)
                md_lines: List[str] = []
                w_ns = cls._W_NS

                def _unwrap_sdt(elems: List[Any], depth: int = 0) -> List[Any]:
                    if depth > 8:
                        return []
                    out_e: List[Any] = []
                    for el in elems:
                        if el.tag == f"{w_ns}sdt":
                            sdt_c = el.find(f"./{w_ns}sdtContent")
                            if sdt_c is not None:
                                out_e.extend(_unwrap_sdt(list(sdt_c), depth + 1))
                        else:
                            out_e.append(el)
                    return out_e

                sections = cls._partition_body_by_sections_rich(doc.element.body)
                active_orient = "portrait"
                active_pg_fmt: Optional[str] = None
                for sec_meta, sec_elems in sections:
                    sec_orient = sec_meta["orientation"]
                    if sec_meta.get("title_pg"):
                        md_lines.append("\n<!-- section:titlepage-unnumbered -->\n")
                    sec_fmt = sec_meta.get("pg_num_fmt")
                    sec_start = sec_meta.get("pg_num_start")
                    if sec_fmt and (sec_fmt != active_pg_fmt or sec_start is not None):
                        if sec_start is not None:
                            md_lines.append(f"\n<!-- section:page-number {sec_fmt} start={sec_start} -->\n")
                        else:
                            md_lines.append(f"\n<!-- section:page-number {sec_fmt} -->\n")
                        active_pg_fmt = sec_fmt
                    if sec_orient != active_orient:
                        md_lines.append(f"\n<!-- section:{sec_orient} -->\n")
                        active_orient = sec_orient
                    for child in _unwrap_sdt(sec_elems):
                        if child.tag == f"{w_ns}p":
                            p = Paragraph(child, doc)
                            style_name = (p.style.name or "").lower() if p.style else ""
                            hm_s = re.search(r"heading\s*([1-6])", style_name)
                            heading_lvl = int(hm_s.group(1)) if hm_s else (1 if style_name == "title" else 0)
                            is_heading = heading_lvl > 0
                            text = cls._extract_markdown_from_ooxml_paragraph(
                                child,
                                is_heading=is_heading,
                                preserve_redlines=preserve_redlines,
                                comments_by_id=comments_by_id,
                                hyperlinks_by_id=hyperlinks_by_id,
                            )
                            if not text:
                                if not cls._paragraph_has_sectpr(child):
                                    md_lines.append("")
                                continue

                            if heading_lvl > 0:
                                md_lines.append(f"{'#' * heading_lvl} {text}\n")
                            elif "list bullet" in style_name:
                                md_lines.append(f"- {text}")
                            elif "list number" in style_name:
                                md_lines.append(f"1. {text}")
                            elif text.startswith("• "):
                                md_lines.append(f"- {text[2:]}")
                            else:
                                md_lines.append(f"{text}\n")
                        elif child.tag == f"{w_ns}tbl":
                            code_fence = cls._extract_code_block_from_ooxml_table(child)
                            if code_fence is not None:
                                md_lines.append(code_fence)
                                continue
                            eq_block = cls._extract_equation_from_ooxml_table(child)
                            if eq_block is not None:
                                md_lines.append(eq_block)
                                continue
                            table_md = []
                            rows = child.findall(f"./{w_ns}tr")
                            for i, tr in enumerate(rows):
                                row_cells = []
                                for tc in tr.findall(f"./{w_ns}tc"):
                                    cell_paras = [
                                        cls._extract_markdown_from_ooxml_paragraph(
                                            cp,
                                            is_heading=(i == 0),
                                            preserve_redlines=preserve_redlines,
                                            comments_by_id=comments_by_id,
                                            hyperlinks_by_id=hyperlinks_by_id,
                                        )
                                        for cp in tc.findall(f"./{w_ns}p")
                                    ]
                                    cell_text = " ".join(cp for cp in cell_paras if cp).replace("\n", " ").strip()
                                    row_cells.append(cell_text)
                                if row_cells:
                                    table_md.append("| " + " | ".join(row_cells) + " |")
                                    if i == 0:
                                        table_md.append("| " + " | ".join(["---"] * len(row_cells)) + " |")
                            if table_md:
                                md_lines.append("\n" + "\n".join(table_md) + "\n")
                        elif child.tag == f"{cls._M_NS}oMathPara" and omml_to_latex is not None:
                            tex = omml_to_latex(child).strip()
                            if tex:
                                md_lines.append(f"\n$${tex}$$\n")
                        elif child.tag == f"{cls._M_NS}oMath" and omml_to_latex is not None:
                            tex = omml_to_latex(child).strip()
                            if tex:
                                md_lines.append(f"${tex}$\n")

                return "\n".join(md_lines)
            except Exception as exc:
                log_suppressed(_logger, f"python-docx import failed for {filepath!r}; falling back to pure XML reader", exc)

        # Pure-Python XML parsing fallback
        return cls._import_via_xml(filepath, preserve_redlines=preserve_redlines)

    @classmethod
    def _import_via_xml(cls, filepath: str, *, preserve_redlines: bool = True) -> str:
        """Extracts text, inline styles, hyperlinks, Track Changes, comments, headings, code blocks, tables, and Portrait <-> Landscape section breaks from .docx via zipfile & XML."""
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"DOCX file not found: {filepath}")

        cls._preflight_validate_docx_file(filepath)
        comments_by_id = cls._load_comments_map_from_docx(filepath) if preserve_redlines else None
        hyperlinks_by_id = cls._load_hyperlinks_map_from_docx(filepath)

        try:
            with zipfile.ZipFile(filepath, "r") as z:
                cls._validate_docx_archive(z)
                if "word/document.xml" not in z.namelist():
                    raise ValueError("Invalid DOCX format: word/document.xml missing")
                # Streaming guard against zip-bomb XML expansion before loading into ElementTree
                total_budget = [0]
                xml_bytes = cls._read_zip_member_bounded(z, "word/document.xml", total_budget=total_budget)
        except UnicodeDecodeError as exc:
            raise ValueError(f"Corrupt or unreadable DOCX archive {os.path.basename(filepath)!r}: {exc}") from exc
        except ValueError:
            raise
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError) as exc:
            raise ValueError(f"Corrupt or unreadable DOCX archive {os.path.basename(filepath)!r}: {exc}") from exc

        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as exc:
            raise ValueError(f"Malformed XML in DOCX archive 'word/document.xml': {exc}") from exc
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        w_ns = cls._W_NS

        body = root.find("w:body", ns)
        if body is None:
            body = root

        def _unwrap_xml_sdt(elems: List[Any], depth: int = 0) -> List[Any]:
            if depth > 8:
                return []
            out_e: List[Any] = []
            for el in elems:
                if el.tag == f"{w_ns}sdt":
                    sdt_c = el.find("./w:sdtContent", ns)
                    if sdt_c is not None:
                        out_e.extend(_unwrap_xml_sdt(list(sdt_c), depth + 1))
                else:
                    out_e.append(el)
            return out_e

        md_lines: List[str] = []
        sections = cls._partition_body_by_sections_rich(body)
        active_orient = "portrait"
        active_pg_fmt: Optional[str] = None
        # Iterate section-partitioned direct children of <w:body> so <w:p> inside <w:tbl> are NOT duplicated
        for sec_meta, sec_elems in sections:
            sec_orient = sec_meta["orientation"]
            if sec_meta.get("title_pg"):
                md_lines.append("\n<!-- section:titlepage-unnumbered -->\n")
            sec_fmt = sec_meta.get("pg_num_fmt")
            sec_start = sec_meta.get("pg_num_start")
            if sec_fmt and (sec_fmt != active_pg_fmt or sec_start is not None):
                if sec_start is not None:
                    md_lines.append(f"\n<!-- section:page-number {sec_fmt} start={sec_start} -->\n")
                else:
                    md_lines.append(f"\n<!-- section:page-number {sec_fmt} -->\n")
                active_pg_fmt = sec_fmt
            if sec_orient != active_orient:
                md_lines.append(f"\n<!-- section:{sec_orient} -->\n")
                active_orient = sec_orient
            for child in _unwrap_xml_sdt(sec_elems):
                if child.tag == f"{w_ns}p":
                    p = child
                    p_style = p.find("./w:pPr/w:pStyle", ns)
                    style_val = p_style.get(f"{w_ns}val", "").lower() if p_style is not None else ""
                    hm_v = re.search(r"heading\s*([1-6])", style_val)
                    heading_lvl = int(hm_v.group(1)) if hm_v else (1 if style_val == "title" else 0)
                    is_heading = heading_lvl > 0

                    p_text = cls._extract_markdown_from_ooxml_paragraph(
                        p,
                        is_heading=is_heading,
                        preserve_redlines=preserve_redlines,
                        comments_by_id=comments_by_id,
                        hyperlinks_by_id=hyperlinks_by_id,
                    )
                    if not p_text:
                        continue

                    if heading_lvl > 0:
                        md_lines.append(f"{'#' * heading_lvl} {p_text}\n")
                    elif "listbullet" in style_val:
                        md_lines.append(f"- {p_text}")
                    elif "listnumber" in style_val:
                        md_lines.append(f"1. {p_text}")
                    elif p_text.startswith("• "):
                        md_lines.append(f"- {p_text[2:]}")
                    else:
                        md_lines.append(f"{p_text}\n")
                elif child.tag == f"{w_ns}tbl":
                    code_fence = cls._extract_code_block_from_ooxml_table(child)
                    if code_fence is not None:
                        md_lines.append(code_fence)
                        continue
                    eq_block = cls._extract_equation_from_ooxml_table(child)
                    if eq_block is not None:
                        md_lines.append(eq_block)
                        continue
                    table_md = []
                    rows = child.findall("./w:tr", ns)
                    for i, tr in enumerate(rows):
                        cells = []
                        for tc in tr.findall("./w:tc", ns):
                            cell_paras = [
                                cls._extract_markdown_from_ooxml_paragraph(
                                    cp,
                                    is_heading=(i == 0),
                                    preserve_redlines=preserve_redlines,
                                    comments_by_id=comments_by_id,
                                    hyperlinks_by_id=hyperlinks_by_id,
                                )
                                for cp in tc.findall("./w:p", ns)
                            ]
                            cell_text = " ".join(cp for cp in cell_paras if cp).replace("\n", " ").strip()
                            cells.append(cell_text)
                        if cells:
                            table_md.append("| " + " | ".join(cells) + " |")
                            if i == 0:
                                table_md.append("| " + " | ".join(["---"] * len(cells)) + " |")
                    if table_md:
                        md_lines.append("\n" + "\n".join(table_md) + "\n")
                elif child.tag == f"{cls._M_NS}oMathPara" and omml_to_latex is not None:
                    tex = omml_to_latex(child).strip()
                    if tex:
                        md_lines.append(f"\n$${tex}$$\n")
                elif child.tag == f"{cls._M_NS}oMath" and omml_to_latex is not None:
                    tex = omml_to_latex(child).strip()
                    if tex:
                        md_lines.append(f"${tex}$\n")

        return "\n".join(md_lines)

    @classmethod
    def import_odt(cls, filepath: str) -> str:
        """Reads a LibreOffice Writer (.odt) file via `OdtExporter.import_odt()` and returns Markdown."""
        from .odt_export import OdtExporter

        return OdtExporter.import_odt(filepath)

    @classmethod
    def extract_docx_comments_and_revisions(cls, docx_path: str) -> Dict[str, Any]:
        """
        Reads native ISO/IEC 29500 OOXML margin comments (`word/comments.xml`),
        Track Changes revisions (`<w:ins>` / `<w:del>`), footnotes (`word/footnotes.xml`),
        headers/footers, and page margins back from a `.docx` file.
        """
        if not os.path.exists(docx_path):
            raise FileNotFoundError(f"DOCX file not found: {docx_path}")

        w_uri = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        w_ns = f"{{{w_uri}}}"
        ns = {"w": w_uri}

        comments: List[Dict[str, Any]] = []
        insertions: List[Dict[str, Any]] = []
        deletions: List[Dict[str, Any]] = []
        revisions: List[Dict[str, Any]] = []
        footnotes: Dict[str, str] = {}
        headers: List[str] = []
        footers: List[str] = []
        page_margins_in: Dict[str, float] = {}
        anchor_map: Dict[str, List[str]] = {}

        try:
            zf_ctx = zipfile.ZipFile(docx_path, "r")
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Corrupt or unreadable DOCX archive {os.path.basename(docx_path)!r}: {exc}") from exc

        with zf_ctx as z:
            try:
                cls._validate_docx_archive(z)
                names = set(z.namelist())
                if "word/document.xml" not in names:
                    raise ValueError("Invalid DOCX format: word/document.xml missing")

                total_budget = [0]
                xml_cache: Dict[str, bytes] = {}
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    if info.filename.lower().endswith((".xml", ".rels")):
                        xml_cache[info.filename] = cls._read_zip_member_bounded(
                            z, info.filename, total_budget=total_budget
                        )
            except UnicodeDecodeError as exc:
                raise ValueError(f"Corrupt or unreadable DOCX archive {os.path.basename(docx_path)!r}: {exc}") from exc
            except ValueError:
                raise
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError) as exc:
                raise ValueError(f"Corrupt or unreadable DOCX archive {os.path.basename(docx_path)!r}: {exc}") from exc

            def _read_xml(member: str) -> ET.Element:
                raw_xml = xml_cache.get(member)
                if raw_xml is None:
                    raw_xml = cls._read_zip_member_bounded(z, member, total_budget=total_budget)
                    _assert_no_xml_xxe(raw_xml, member)
                try:
                    return ET.fromstring(raw_xml)
                except ET.ParseError as exc:
                    raise ValueError(f"Malformed XML in DOCX archive member {member!r}: {exc}") from exc

            doc_root = _read_xml("word/document.xml")

            # Track open commentRangeStart/End IDs in document order so nested or overlapping
            # margin comments capture the exact anchored <w:t> text spans.
            active_comment_ids: List[str] = []
            for elem in doc_root.iter():
                tag = elem.tag
                if tag == f"{w_ns}commentRangeStart":
                    cid = elem.get(f"{w_ns}id")
                    if cid is not None:
                        active_comment_ids.append(cid)
                        anchor_map.setdefault(cid, [])
                elif tag == f"{w_ns}commentRangeEnd":
                    cid = elem.get(f"{w_ns}id")
                    if cid in active_comment_ids:
                        active_comment_ids.remove(cid)
                elif tag in (f"{w_ns}t", f"{w_ns}delText") and elem.text and active_comment_ids:
                    for cid in active_comment_ids:
                        anchor_map[cid].append(elem.text)
                elif tag == f"{w_ns}ins":
                    rev_text = "".join(
                        t.text for t in elem.findall(".//w:t", ns) if t.text
                    )
                    entry = {
                        "id": elem.get(f"{w_ns}id", ""),
                        "type": "ins",
                        "author": elem.get(f"{w_ns}author", ""),
                        "date": elem.get(f"{w_ns}date", ""),
                        "text": rev_text,
                    }
                    insertions.append(entry)
                    revisions.append(entry)
                elif tag == f"{w_ns}del":
                    # ISO/IEC 29500 stores deleted runs in <w:delText>; fall back to <w:t> for non-standard producers
                    del_parts = [
                        t.text for t in elem.findall(".//w:delText", ns) if t.text
                    ]
                    if not del_parts:
                        del_parts = [
                            t.text for t in elem.findall(".//w:t", ns) if t.text
                        ]
                    entry = {
                        "id": elem.get(f"{w_ns}id", ""),
                        "type": "del",
                        "author": elem.get(f"{w_ns}author", ""),
                        "date": elem.get(f"{w_ns}date", ""),
                        "text": "".join(del_parts),
                    }
                    deletions.append(entry)
                    revisions.append(entry)

            # Page margins from sectPr/pgMar (OOXML stores dimensions in twips: 1440 dxa = 1 inch)
            pg_mar = doc_root.find(".//w:sectPr/w:pgMar", ns)
            if pg_mar is not None:
                for side in ("top", "right", "bottom", "left"):
                    raw_val = pg_mar.get(f"{w_ns}{side}")
                    if raw_val is not None:
                        try:
                            page_margins_in[side] = round(int(raw_val) / 1440.0, 4)
                        except ValueError as exc:
                            log_suppressed(_logger, f"Ignored non-integer pgMar {side!r} value {raw_val!r}", exc)

            # Native comments part
            if "word/comments.xml" in names:
                c_root = _read_xml("word/comments.xml")
                for c_elem in c_root.findall("w:comment", ns):
                    cid = c_elem.get(f"{w_ns}id", "")
                    c_text = "".join(t.text for t in c_elem.findall(".//w:t", ns) if t.text).strip()
                    quoted = "".join(anchor_map.get(cid, [])).strip()
                    comments.append({
                        "id": cid,
                        "author": c_elem.get(f"{w_ns}author", ""),
                        "initials": c_elem.get(f"{w_ns}initials", ""),
                        "date": c_elem.get(f"{w_ns}date", ""),
                        "text": c_text,
                        "quoted_text": quoted,
                        "anchor_text": quoted,
                    })

            # Native footnotes part
            if "word/footnotes.xml" in names:
                f_root = _read_xml("word/footnotes.xml")
                for f_elem in f_root.findall("w:footnote", ns):
                    fid = f_elem.get(f"{w_ns}id", "")
                    f_type = (f_elem.get(f"{w_ns}type", "") or "").lower()
                    # Skip mandatory Word separator (id=-1) and continuationSeparator (id=0) records
                    if f_type in ("separator", "continuationseparator"):
                        continue
                    try:
                        if int(fid) <= 0:
                            continue
                    except ValueError as exc:
                        log_suppressed(_logger, f"Non-integer footnote id {fid!r} preserved as string key", exc)
                    f_text = "".join(t.text for t in f_elem.findall(".//w:t", ns) if t.text).strip()
                    if f_text:
                        footnotes[fid] = f_text

            # Headers & footers
            for member in sorted(names):
                if re.fullmatch(r"word/header\d*\.xml", member):
                    h_root = _read_xml(member)
                    h_txt = "".join(t.text for t in h_root.findall(".//w:t", ns) if t.text).strip()
                    if h_txt:
                        headers.append(h_txt)
                elif re.fullmatch(r"word/footer\d*\.xml", member):
                    ft_root = _read_xml(member)
                    ft_txt = "".join(t.text for t in ft_root.findall(".//w:t", ns) if t.text).strip()
                    if ft_txt:
                        footers.append(ft_txt)

        return {
            "comments": comments,
            "insertions": insertions,
            "deletions": deletions,
            "revisions": revisions,
            "footnotes": footnotes,
            "headers": headers,
            "footers": footers,
            "page_margins_in": page_margins_in,
        }

    @classmethod
    def extract_docx_comments(cls, docx_path: str) -> List[Dict[str, Any]]:
        """Read `word/comments.xml` from a `.docx` file returning `[{'id', 'author', 'date', 'text', 'quoted_text', ...}]`."""
        meta = cls.extract_docx_comments_and_revisions(docx_path)
        return list(meta.get("comments", []))

    # -------------------------------------------------------------------------
    # 2. Document Export (.docx, .odt, .rtf)
    # -------------------------------------------------------------------------
    @classmethod
    def _has_ooxml_pro_features(
        cls,
        markdown_text: str,
        comments: Optional[List[Any]],
        track_changes: Optional[List[Any]],
        footnotes: Optional[Dict[str, str]],
        page_margins_in: Optional[Any],
        header_text: Optional[str],
        footer_text: Optional[str],
    ) -> bool:
        if any(x is not None for x in (comments, track_changes, footnotes, page_margins_in, header_text, footer_text)):
            return True
        if not markdown_text:
            return False
        # Strictly O(N) feature presence probes (no backtracking DOTALL regexes)
        for open_tok, close_tok in (("{++", "++}"), ("{--", "--}"), ("{>>", "<<}")):
            oi = markdown_text.find(open_tok)
            if oi != -1 and markdown_text.find(close_tok, oi + len(open_tok)) != -1:
                return True
        sub_i = markdown_text.find("{~~")
        if sub_i != -1:
            arr_i = markdown_text.find("~>", sub_i + 3)
            if arr_i != -1 and markdown_text.find("~~}", arr_i + 2) != -1:
                return True
        if "[^comment:" in markdown_text:
            return True
        if "]:" in markdown_text and "[^" in markdown_text:
            if re.search(r"\[\^[a-zA-Z0-9_\-]+\]:", markdown_text):
                return True
        return False

    @classmethod
    def _resolve_local_image_asset(
        cls,
        raw_target: str,
        output_path: str,
        base_dir: Optional[str] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Resolve a local Markdown image target strictly within safe root containment.

        Returns `(resolved_image_path, svg_vector_path)` where `svg_vector_path` is set
        whenever the resolved asset is an `.svg` OR a contained sibling `.svg` exists
        beside a `.png`/`.jpg`/`.jpeg` image. Blocks `..` traversal, out-of-root absolute
        paths, remote URLs, and escaping symlinks.
        """
        cleaned = (raw_target or "").strip()
        if not cleaned or "\x00" in cleaned:
            return None, None
        low = cleaned.lower()
        if low.startswith(_REMOTE_URI_PREFIXES):
            return None, None

        norm_slashes = cleaned.replace("\\", "/")
        path_parts = [part for part in norm_slashes.split("/") if part]
        if ".." in path_parts:
            _logger.warning("Blocked parent-traversal Markdown image path (LFI protection): %r", raw_target)
            return None, None

        out_root = os.path.realpath(os.path.dirname(os.path.abspath(output_path)))
        is_abs = os.path.isabs(cleaned) or bool(re.match(r"^[A-Za-z]:", cleaned))
        if base_dir:
            allowed_roots = [os.path.realpath(os.path.abspath(base_dir))]
        else:
            # Never fall back to os.getcwd() (prevents CWD LFI); reject absolute paths when base_dir is None
            if is_abs:
                _logger.warning("Blocked absolute Markdown image path with base_dir=None (LFI protection): %r", raw_target)
                return None, None
            allowed_roots = [out_root]

        roots_to_check = allowed_roots

        matched_cand: Optional[str] = None
        matched_root: Optional[str] = None
        blocked_escape = False
        for root in roots_to_check:
            cand = cleaned if is_abs else os.path.join(root, norm_slashes)
            if not _is_within_root(cand, root):
                blocked_escape = True
                continue
            if os.path.isfile(cand):
                matched_cand = cand
                matched_root = root
                break

        if not matched_cand or not matched_root:
            if blocked_escape:
                _logger.warning("Blocked out-of-root Markdown image path (LFI protection): %r", raw_target)
            return None, None

        _, ext = os.path.splitext(matched_cand)
        ext_low = ext.lower()
        if ext_low not in _SUPPORTED_LOCAL_IMAGE_EXTS:
            return None, None

        real_primary = os.path.realpath(matched_cand)
        if ext_low == ".svg":
            return real_primary, real_primary

        sib_svg = os.path.splitext(matched_cand)[0] + ".svg"
        if _is_within_root(sib_svg, matched_root) and os.path.isfile(sib_svg):
            return real_primary, os.path.realpath(sib_svg)

        return real_primary, None

    @classmethod
    def export_docx(
        cls,
        markdown_text: str,
        output_path: str,
        title: str = "Manuscript",
        author: str = "Author",
        bibliography: Optional[str] = None,
        comments: Optional[List[Dict[str, Any]]] = None,
        track_changes: Optional[List[Dict[str, Any]]] = None,
        footnotes: Optional[Dict[str, str]] = None,
        page_margins_in: Optional[Any] = None,
        header_text: Optional[str] = None,
        footer_text: Optional[str] = None,
        base_dir: Optional[str] = None,
    ) -> str:
        """
        Exports Markdown text to a professional ISO/IEC 29500 Microsoft Word `.docx` document.
        Supports native OOXML Track Changes (`<w:ins>` / `<w:del>`), margin comments
        (`word/comments.xml`), native footnotes (`word/footnotes.xml`), custom page margins,
        running headers/footers, and native `<asvg:svgBlip>` vector SVG + 600-DPI PNG images.
        """
        if not output_path or not str(output_path).strip():
            raise ValueError("Output path must not be empty.")
        if os.path.isdir(output_path):
            raise ValueError(f"Output path is a directory: {output_path!r}")

        # Strip XML 1.0 illegal control characters / surrogates before any OOXML serialization
        markdown_text = _xml_safe_text(markdown_text)
        title = _xml_safe_text(title)
        author = _xml_safe_text(author)
        bibliography = _xml_safe_text(bibliography) if bibliography is not None else None
        header_text = _xml_safe_text(header_text) if header_text is not None else None
        footer_text = _xml_safe_text(footer_text) if footer_text is not None else None

        # Bypass python-docx when pro OOXML features are requested (python-docx lacks native
        # <w:ins>/<w:del> Track Changes, word/comments.xml, and word/footnotes.xml emitters)
        # or for large (>32 KiB) documents where pure OOXML avoids lxml DOM bloat.
        use_native_ooxml = len(markdown_text) >= 32_768 or cls._has_ooxml_pro_features(
            markdown_text, comments, track_changes, footnotes,
            page_margins_in, header_text, footer_text,
        )
        if not use_native_ooxml and cls.is_available():
            try:
                cls._export_via_docx(
                    markdown_text, output_path, title, author, bibliography, base_dir=base_dir
                )
                return output_path
            except Exception as exc:
                log_suppressed(
                    _logger,
                    f"python-docx export failed for {output_path!r}; falling back to pure OOXML emitter",
                    exc,
                )
        # Full ISO/IEC 29500 pure-Python OOXML .docx generator (also python-docx & Word/LO compatible)
        return cls._export_via_pure_docx(
            markdown_text,
            output_path,
            title,
            author,
            bibliography,
            comments=comments,
            track_changes=track_changes,
            footnotes=footnotes,
            page_margins_in=page_margins_in,
            header_text=header_text,
            footer_text=footer_text,
            base_dir=base_dir,
        )

    @classmethod
    def _build_ooxml_comments_xml(cls, comments_registry: List[Dict[str, Any]]) -> str:
        """Build a valid ISO/IEC 29500 `word/comments.xml` part from registered comment entries."""
        c_nodes: List[str] = []
        for c_entry in comments_registry:
            cid = c_entry["id"]
            c_auth = html.escape(_xml_safe_text(c_entry.get("author", "Reviewer")), quote=True)
            c_date = html.escape(_xml_safe_text(c_entry.get("date", "")), quote=True)
            c_init = html.escape(_xml_safe_text(c_entry.get("initials", "RV")), quote=True)
            c_txt = html.escape(_xml_safe_text(c_entry.get("text", "")), quote=False)
            c_nodes.append(
                f'  <w:comment w:id="{cid}" w:author="{c_auth}" w:date="{c_date}" w:initials="{c_init}">\n'
                '    <w:p><w:pPr><w:pStyle w:val="CommentText"/></w:pPr>'
                f'<w:r><w:t xml:space="preserve">{c_txt}</w:t></w:r></w:p>\n'
                "  </w:comment>"
            )
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">\n'
            + "\n".join(c_nodes)
            + "\n</w:comments>"
        )

    @classmethod
    def _export_via_docx(
        cls,
        markdown_text: str,
        output_path: str,
        title: str,
        author: str,
        bibliography: Optional[str],
        base_dir: Optional[str] = None,
        comments: Optional[List[Dict[str, Any]]] = None,
        track_changes: Optional[List[Dict[str, Any]]] = None,
    ):
        import docx
        from docx.shared import Pt, Inches, RGBColor
        from docx.enum.section import WD_ORIENT, WD_SECTION
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        doc = docx.Document()
        try:
            normal_style = doc.styles["Normal"]
            normal_style.font.name = "Georgia"
            normal_style.font.size = Pt(11)
        except Exception as exc:
            log_suppressed(_logger, "Could not set Normal base font in python-docx template", exc)

        for section in doc.sections:
            section.top_margin = Inches(1.0)
            section.bottom_margin = Inches(1.0)
            section.left_margin = Inches(1.0)
            section.right_margin = Inches(1.0)

        now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        default_author = (author or "Author").strip() or "Author"
        default_initials = "".join(w[0].upper() for w in default_author.split()[:2]) or "AU"

        comments_registry: List[Dict[str, Any]] = []
        pending_explicit_comments: List[Dict[str, Any]] = []

        def _register_comment(
            text_val: str,
            c_author: Optional[str] = None,
            initials: Optional[str] = None,
            date_val: Optional[str] = None,
            anchor: str = "",
        ) -> int:
            cid = len(comments_registry)
            auth = (c_author or default_author or "Reviewer").strip() or "Reviewer"
            init = (initials or "".join(w[0].upper() for w in auth.split()[:2]) or default_initials)
            entry = {
                "id": cid,
                "author": auth,
                "initials": init,
                "date": date_val or now_iso,
                "text": str(text_val or ""),
                "anchor": str(anchor or ""),
                "placed": False,
            }
            comments_registry.append(entry)
            return cid

        for raw_c in (comments or []):
            if isinstance(raw_c, str):
                cid = _register_comment(raw_c)
            elif isinstance(raw_c, dict):
                anchor_val = (
                    raw_c.get("anchor")
                    or raw_c.get("quoted_text")
                    or raw_c.get("quote")
                    or ""
                )
                cid = _register_comment(
                    raw_c.get("text", ""),
                    c_author=raw_c.get("author"),
                    initials=raw_c.get("initials"),
                    date_val=raw_c.get("date"),
                    anchor=str(anchor_val),
                )
            else:
                continue
            pending_explicit_comments.append(comments_registry[cid])

        pending_revisions: List[Dict[str, Any]] = []
        for raw_tc in (track_changes or []):
            if isinstance(raw_tc, dict):
                pending_revisions.append({
                    "type": str(raw_tc.get("type", "ins")).lower(),
                    "text": str(raw_tc.get("text", "")),
                    "old": str(raw_tc.get("old", "")),
                    "new": str(raw_tc.get("new", "")),
                    "author": str(raw_tc.get("author") or default_author),
                    "date": str(raw_tc.get("date") or now_iso),
                    "anchor": str(raw_tc.get("anchor") or ""),
                    "placed": False,
                })

        rev_state: Dict[str, Any] = {
            "rev_counter": [0],
            "author": default_author,
            "date": now_iso,
            "comments_registry": comments_registry,
            "pending_explicit_comments": pending_explicit_comments,
            "pending_revisions": pending_revisions,
            "register_comment": _register_comment,
        }

        # Title & Author use native Title/Subtitle styles so body font-consistency audits remain clean
        title = _xml_safe_text(title)
        author = _xml_safe_text(author)
        markdown_text = _xml_safe_text(markdown_text)
        bibliography = _xml_safe_text(bibliography) if bibliography is not None else None

        p_title = doc.add_paragraph(style="Title")
        run_title = p_title.add_run(title)
        run_title.font.name = "Georgia"
        run_title.font.size = Pt(24)
        run_title.bold = True
        p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER

        p_author = doc.add_paragraph(style="Subtitle")
        run_auth = p_author.add_run(author)
        run_auth.font.name = "Georgia"
        run_auth.font.size = Pt(13)
        run_auth.italic = True
        p_author.alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_paragraph()

        # Parse Markdown
        lines = markdown_text.split("\n")
        in_code_block = False
        code_lines: List[str] = []
        code_lang = ""
        in_math_block = False
        math_lines: List[str] = []
        math_closer = "$$"
        in_math_env = False
        math_env_name = ""
        math_env_depth = 0
        eq_counter = [0]
        in_table = False
        table_lines: List[str] = []
        svg_tmp_ctx = tempfile.TemporaryDirectory(prefix="multiwriter_md_svg_")
        svg_counter = 0
        mermaid_counter = 0
        current_orientation = "portrait"
        current_pagenum_fmt: Optional[str] = None
        current_title_pg = False
        has_section_md_content = False
        pending_caption: Optional[str] = None
        bookmark_state: Dict[str, Any] = {"next_id": 1, "seen": set()}

        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        def _wrap_heading_bookmark(p_obj, raw_anchor_src: str) -> str:
            bm_name = _alloc_unique_bookmark(raw_anchor_src, bookmark_state["seen"])
            bm_id = str(bookmark_state["next_id"])
            bookmark_state["next_id"] += 1
            p_el = p_obj._p
            pPr = p_el.find(qn("w:pPr"))
            ins_idx = (list(p_el).index(pPr) + 1) if pPr is not None else 0
            bm_start = OxmlElement("w:bookmarkStart")
            bm_start.set(qn("w:id"), bm_id)
            bm_start.set(qn("w:name"), bm_name)
            bm_end = OxmlElement("w:bookmarkEnd")
            bm_end.set(qn("w:id"), bm_id)
            p_el.insert(ins_idx, bm_start)
            p_el.append(bm_end)
            return bm_name

        _sectpr_after_pgnum = frozenset({
            qn("w:cols"), qn("w:formProt"), qn("w:vAlign"), qn("w:noEndnote"),
            qn("w:titlePg"), qn("w:textDirection"), qn("w:bidi"), qn("w:rtlGutter"),
            qn("w:docGrid"), qn("w:printerSettings"), qn("w:sectPrChange"),
        })

        def _clear_story(story) -> None:
            for p_st in list(story.paragraphs):
                for ch in list(p_st._p):
                    if ch.tag != qn("w:pPr"):
                        p_st._p.remove(ch)

        def _set_sec_pgnum(sec, fmt: Optional[str], start: Optional[int]) -> None:
            sect_pr = sec._sectPr
            for old in list(sect_pr.findall(qn("w:pgNumType"))):
                sect_pr.remove(old)
            ooxml_fmt = _PAGENUM_FMT_TO_OOXML.get(fmt) if fmt is not None else None
            if ooxml_fmt is None and start is None:
                return
            pg_num = OxmlElement("w:pgNumType")
            if ooxml_fmt is not None:
                pg_num.set(qn("w:fmt"), ooxml_fmt)
            if start is not None:
                pg_num.set(qn("w:start"), str(max(1, int(start))))
            children = list(sect_pr)
            ins_idx = len(children)
            for idx_c, ch in enumerate(children):
                if ch.tag in _sectpr_after_pgnum:
                    ins_idx = idx_c
                    break
            sect_pr.insert(ins_idx, pg_num)

        def _set_sec_footer_numbering(sec, fmt: Optional[str], suppress_first: bool = False) -> None:
            sec.header.is_linked_to_previous = False
            sec.footer.is_linked_to_previous = False
            sec.first_page_header.is_linked_to_previous = False
            sec.first_page_footer.is_linked_to_previous = False
            if suppress_first:
                sec.different_first_page_header_footer = True
                _clear_story(sec.first_page_header)
                _clear_story(sec.first_page_footer)
            else:
                sec.different_first_page_header_footer = False
                for old_tp in list(sec._sectPr.findall(qn("w:titlePg"))):
                    sec._sectPr.remove(old_tp)
            _clear_story(sec.footer)
            if fmt in (None, "none", "gobble"):
                return
            ftr_p = sec.footer.paragraphs[0]
            ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            ftr_p._p.append(
                parse_xml(
                    f'<w:fldSimple {nsdecls("w")} w:instr="PAGE">'
                    '<w:r><w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/>'
                    '<w:sz w:val="18"/><w:color w:val="475569"/></w:rPr><w:t></w:t></w:r>'
                    "</w:fldSimple>"
                )
            )

        def _add_oriented_section(orient: str):
            new_sec = doc.add_section(WD_SECTION.NEW_PAGE)
            if orient == "landscape":
                new_sec.orientation = WD_ORIENT.LANDSCAPE
                if new_sec.page_width < new_sec.page_height:
                    new_sec.page_width, new_sec.page_height = new_sec.page_height, new_sec.page_width
            else:
                new_sec.orientation = WD_ORIENT.PORTRAIT
                if new_sec.page_width > new_sec.page_height:
                    new_sec.page_width, new_sec.page_height = new_sec.page_height, new_sec.page_width
            new_sec.top_margin = Inches(1.0)
            new_sec.bottom_margin = Inches(1.0)
            new_sec.left_margin = Inches(1.0)
            new_sec.right_margin = Inches(1.0)
            new_sec.header.is_linked_to_previous = False
            new_sec.footer.is_linked_to_previous = False
            new_sec.first_page_header.is_linked_to_previous = False
            new_sec.first_page_footer.is_linked_to_previous = False
            return new_sec

        def _flush_table():
            nonlocal in_table, table_lines, has_section_md_content
            if not table_lines:
                in_table = False
                return
            parsed_rows = []
            for raw_idx, raw_row in enumerate(table_lines):
                cells = _split_markdown_pipe_row(raw_row)
                if raw_idx == 1 and all(re.match(r'^:?-+:?$', c) for c in cells):
                    continue
                parsed_rows.append(cells)
            if parsed_rows:
                ncols = max(len(r) for r in parsed_rows)
                if ncols > 0:
                    tbl = doc.add_table(rows=len(parsed_rows), cols=ncols)
                    try:
                        tbl.style = "Table Grid"
                    except Exception as exc:
                        log_suppressed(_logger, "Table Grid style unavailable in python-docx template", exc)
                    for r_idx, row_cells in enumerate(parsed_rows):
                        tr_pr = tbl.rows[r_idx]._tr.get_or_add_trPr()
                        tr_pr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
                        if r_idx == 0:
                            tr_pr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))
                        for c_idx in range(ncols):
                            raw_val = row_cells[c_idx] if c_idx < len(row_cells) else ""
                            diag_pair, val = _parse_diag_cell(raw_val)
                            cell = tbl.cell(r_idx, c_idx)
                            if diag_pair is not None:
                                tc_pr = cell._tc.get_or_add_tcPr()
                                tc_bdr = tc_pr.find(qn("w:tcBorders"))
                                if tc_bdr is None:
                                    tc_bdr = OxmlElement("w:tcBorders")
                                    tc_pr.append(tc_bdr)
                                tc_bdr.append(
                                    parse_xml(
                                        f'<w:tl2br {nsdecls("w")} w:val="single" w:sz="4" w:space="0" w:color="64748B"/>'
                                    )
                                )
                            cell_p = cell.paragraphs[0]
                            cls._add_styled_runs(cell_p, val, rev_state=rev_state)
                            if r_idx == 0:
                                for run in cell_p.runs:
                                    run.bold = True
                    has_section_md_content = True
            table_lines = []
            in_table = False

        def _switch_section_orientation(target_orient: str) -> None:
            nonlocal current_orientation, has_section_md_content, current_title_pg
            norm_orient = "landscape" if str(target_orient).strip().lower() == "landscape" else "portrait"
            if norm_orient == current_orientation:
                return
            new_sec = _add_oriented_section(norm_orient)
            if current_pagenum_fmt is not None:
                _set_sec_pgnum(new_sec, current_pagenum_fmt, None)
                _set_sec_footer_numbering(new_sec, current_pagenum_fmt, suppress_first=False)
            current_orientation = norm_orient
            current_title_pg = False
            has_section_md_content = False

        def _apply_pagenum_directive(fmt: str, start: Optional[int]) -> None:
            nonlocal current_pagenum_fmt, has_section_md_content, current_title_pg
            if has_section_md_content or current_title_pg:
                sec = _add_oriented_section(current_orientation)
                has_section_md_content = False
                current_title_pg = False
            else:
                sec = doc.sections[-1]
            _set_sec_pgnum(sec, fmt, start)
            _set_sec_footer_numbering(sec, fmt, suppress_first=False)
            current_pagenum_fmt = fmt

        def _apply_titlepage_unnumbered() -> None:
            nonlocal current_title_pg, has_section_md_content
            if has_section_md_content:
                sec = _add_oriented_section(current_orientation)
                has_section_md_content = False
            else:
                sec = doc.sections[-1]
            _set_sec_footer_numbering(sec, current_pagenum_fmt, suppress_first=True)
            current_title_pg = True

        def _peek_following_caption(start_idx: int) -> Tuple[Optional[str], int]:
            j = start_idx
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines):
                cand = lines[j].strip()
                m_cmt = _MERMAID_CAPTION_COMMENT_RE.match(cand)
                if m_cmt:
                    return m_cmt.group(1).strip(), j + 1
                m_fig = _ITALIC_FIGURE_CAPTION_RE.match(cand)
                if m_fig:
                    return m_fig.group(1).strip(), j + 1
            return None, start_idx

        def _embed_mermaid_block(mermaid_src: str, explicit_cap: Optional[str]) -> None:
            nonlocal mermaid_counter
            mermaid_counter += 1
            svg_p, png_p = cls._render_mermaid_to_svg_and_png(
                mermaid_src, svg_tmp_ctx.name, mermaid_counter, theme="light"
            )
            if svg_p and png_p:
                from multiwriter.docx_engine.svg_vector import embed_svg_blip_in_docx_run

                max_w = 8.5 if current_orientation == "landscape" else 6.0
                max_h = 5.5 if current_orientation == "landscape" else 7.5
                fit_w, _ = _fit_docx_image_dimensions_in(png_p, max_w_in=max_w, max_h_in=max_h)
                caption_text = cls._extract_mermaid_caption(mermaid_src, mermaid_counter, explicit_cap)

                p_img = doc.add_paragraph(style="Caption")
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.paragraph_format.keep_with_next = True
                p_img.paragraph_format.widow_control = True
                ok_svg = embed_svg_blip_in_docx_run(p_img.add_run(), svg_p, png_p, fit_w)
                if not ok_svg:
                    p_img.add_run().add_picture(png_p, width=Inches(fit_w))

                p_cap = doc.add_paragraph(style="Caption")
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_cap.paragraph_format.widow_control = True
                r_cap = p_cap.add_run(caption_text)
                r_cap.font.name = "Georgia"
                r_cap.font.size = Pt(9.5)
                r_cap.italic = True
                return
            cls._add_docx_code_block(doc, mermaid_src, "mermaid")

        def _add_display_math_block(math_body: str) -> None:
            from docx.enum.table import WD_TABLE_ALIGNMENT

            body_clean = (math_body or "").strip()
            if not body_clean:
                return
            plan_items: List[Dict[str, Any]] = []
            if build_display_equation_omml_plan is not None:
                try:
                    plan_items = build_display_equation_omml_plan(body_clean, eq_counter=eq_counter)
                except Exception as exc:
                    log_suppressed(_logger, f"OMML display math plan failed for {body_clean[:60]!r}", exc)
                    plan_items = []
            elif latex_equation_to_omml_paras is not None:
                try:
                    omml_paras = latex_equation_to_omml_paras(body_clean)
                    plan_items = [
                        {"omml_para": omp, "line_labels": [], "has_numbers": False, "per_line": False}
                        for omp in (omml_paras or [])
                    ]
                except Exception as exc:
                    log_suppressed(_logger, f"OMML display math conversion failed for {body_clean[:60]!r}", exc)
                    plan_items = []

            if plan_items:
                avail_dxa = 12960 if current_orientation == "landscape" else 9360
                num_dxa = 1296
                eq_dxa = max(3600, avail_dxa - num_dxa)
                for item in plan_items:
                    omp = item["omml_para"]
                    line_labels = list(item.get("line_labels") or [])
                    if item.get("has_numbers") and line_labels:
                        tbl = doc.add_table(rows=1, cols=2)
                        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                        tbl._tbl.tblPr.append(
                            parse_xml(
                                f'<w:tblBorders {nsdecls("w")}>'
                                '<w:top w:val="none"/><w:left w:val="none"/>'
                                '<w:bottom w:val="none"/><w:right w:val="none"/>'
                                '<w:insideH w:val="none"/><w:insideV w:val="none"/>'
                                "</w:tblBorders>"
                            )
                        )
                        tbl.rows[0]._tr.get_or_add_trPr().append(
                            parse_xml(f'<w:cantSplit {nsdecls("w")}/>')
                        )
                        c_eq, c_num = tbl.rows[0].cells[0], tbl.rows[0].cells[1]
                        for cell_obj, cell_w in ((c_eq, eq_dxa), (c_num, num_dxa)):
                            tc_pr = cell_obj._tc.get_or_add_tcPr()
                            for old_w in list(tc_pr.findall(qn("w:tcW"))):
                                tc_pr.remove(old_w)
                            tc_pr.append(parse_xml(f'<w:tcW {nsdecls("w")} w:w="{cell_w}" w:type="dxa"/>'))
                            tc_pr.append(parse_xml(f'<w:vAlign {nsdecls("w")} w:val="center"/>'))

                        p_eq = c_eq.paragraphs[0]
                        p_eq.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        p_eq.paragraph_format.widow_control = True
                        p_eq.paragraph_format.keep_together = True
                        p_eq._p.append(parse_xml(_serialize_omml_elem(omp)))

                        for lbl_idx, lbl_txt in enumerate(line_labels):
                            p_num = c_num.paragraphs[0] if lbl_idx == 0 else c_num.add_paragraph()
                            p_num.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                            p_num.paragraph_format.widow_control = True
                            p_num.paragraph_format.keep_together = True
                            p_num.paragraph_format.space_before = Pt(1)
                            p_num.paragraph_format.space_after = Pt(1)
                            if lbl_txt:
                                r_num = p_num.add_run(lbl_txt)
                                r_num.font.name = "Georgia"
                                r_num.font.size = Pt(11)
                                r_num.font.color.rgb = RGBColor(0x47, 0x55, 0x69)
                    else:
                        p_eq = doc.add_paragraph()
                        p_eq.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        p_eq.paragraph_format.widow_control = True
                        p_eq.paragraph_format.keep_together = True
                        p_eq._p.append(parse_xml(_serialize_omml_elem(omp)))
                return
            p_fb = doc.add_paragraph()
            p_fb.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_fb.add_run(body_clean)

        try:
            line_idx = 0
            while line_idx < len(lines):
                line = lines[line_idx]
                line_idx += 1
                stripped = line.strip()
                if stripped.startswith("```"):
                    if in_code_block:
                        if stripped.strip("`") != "":
                            code_lines.append(line)
                            continue
                        in_code_block = False
                        block_src = "\n".join(code_lines)
                        block_lang = code_lang
                        code_lines = []
                        code_lang = ""
                        if block_lang.strip().lower() == "mermaid":
                            cap_to_use = pending_caption
                            pending_caption = None
                            if not cap_to_use:
                                follow_cap, next_idx = _peek_following_caption(line_idx)
                                if follow_cap:
                                    cap_to_use = follow_cap
                                    line_idx = next_idx
                            _embed_mermaid_block(block_src, cap_to_use)
                            has_section_md_content = True
                        else:
                            pending_caption = None
                            cls._add_docx_code_block(doc, block_src, block_lang)
                            has_section_md_content = True
                    else:
                        if in_table:
                            _flush_table()
                        in_code_block = True
                        code_lines = []
                        code_lang = stripped[3:].strip()
                    continue

                if in_code_block:
                    code_lines.append(line)
                    continue

                if in_math_env:
                    math_lines.append(line)
                    open_tok = f"\\begin{{{math_env_name}}}"
                    close_tok = f"\\end{{{math_env_name}}}"
                    math_env_depth += line.count(open_tok) - line.count(close_tok)
                    if math_env_depth <= 0:
                        in_math_env = False
                        _add_display_math_block("\n".join(math_lines))
                        math_lines = []
                        math_env_name = ""
                        math_env_depth = 0
                        has_section_md_content = True
                    continue

                if in_math_block:
                    if stripped.endswith(math_closer):
                        tail = stripped[: -len(math_closer)].strip()
                        if tail:
                            math_lines.append(tail)
                        in_math_block = False
                        _add_display_math_block("\n".join(math_lines))
                        math_lines = []
                        has_section_md_content = True
                    else:
                        math_lines.append(line)
                    continue

                # Display math blocks: $$...$$, \[...\], or bare \begin{align|equation|gather|split|multline|flalign|cases|pmatrix|bmatrix}...
                if stripped.startswith("$$"):
                    if in_table:
                        _flush_table()
                    pending_caption = None
                    if len(stripped) > 4 and stripped.endswith("$$"):
                        _add_display_math_block(stripped[2:-2])
                        has_section_md_content = True
                    else:
                        in_math_block = True
                        math_closer = "$$"
                        first_bit = stripped[2:].strip()
                        math_lines = [first_bit] if first_bit else []
                    continue
                if stripped.startswith(r"\["):
                    if in_table:
                        _flush_table()
                    pending_caption = None
                    if len(stripped) > 4 and stripped.endswith(r"\]"):
                        _add_display_math_block(stripped[2:-2])
                        has_section_md_content = True
                    else:
                        in_math_block = True
                        math_closer = r"\]"
                        first_bit = stripped[2:].strip()
                        math_lines = [first_bit] if first_bit else []
                    continue
                m_disp_env = _DISPLAY_MATH_BEGIN_RE.match(stripped)
                if m_disp_env:
                    if in_table:
                        _flush_table()
                    pending_caption = None
                    env_nm = m_disp_env.group(1)
                    open_tok = f"\\begin{{{env_nm}}}"
                    close_tok = f"\\end{{{env_nm}}}"
                    depth = stripped.count(open_tok) - stripped.count(close_tok)
                    if depth <= 0:
                        _add_display_math_block(stripped)
                        has_section_md_content = True
                    else:
                        in_math_env = True
                        math_env_name = env_nm
                        math_env_depth = depth
                        math_lines = [line]
                    continue

                # Markdown pipe table accumulation
                if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
                    pending_caption = None
                    in_table = True
                    table_lines.append(stripped)
                    continue
                elif in_table:
                    _flush_table()

                if not stripped:
                    continue

                # Mid-document Portrait <-> Landscape section break markers
                sec_m = _SECTION_ORIENT_RE.match(stripped)
                if sec_m:
                    pending_caption = None
                    _switch_section_orientation(sec_m.group(1).lower())
                    continue

                # Per-section page numbering & unnumbered title-page markers
                tp_m = _SECTION_TITLEPAGE_UNNUMBERED_RE.match(stripped)
                if tp_m:
                    pending_caption = None
                    _apply_titlepage_unnumbered()
                    continue

                pg_m = _SECTION_PAGENUM_RE.match(stripped)
                if pg_m:
                    pending_caption = None
                    pg_fmt = _normalize_pagenum_fmt(pg_m.group(1))
                    pg_start = int(pg_m.group(2)) if pg_m.group(2) else None
                    _apply_pagenum_directive(pg_fmt, pg_start)
                    continue

                # Explicit preceding caption comment for an upcoming Mermaid diagram
                cap_m = _MERMAID_CAPTION_COMMENT_RE.match(stripped)
                if cap_m:
                    pending_caption = cap_m.group(1).strip()
                    continue

                img_m = _MD_IMAGE_LINE_RE.match(stripped)
                if img_m:
                    pending_caption = None
                    alt_text = (img_m.group(1) or "").strip()
                    raw_target = (img_m.group(2) or img_m.group(3) or "").strip()
                    primary_path, svg_path = cls._resolve_local_image_asset(
                        raw_target, output_path, base_dir=base_dir
                    )
                    if primary_path:
                        embedded_ok = False
                        max_w = 8.5 if current_orientation == "landscape" else 6.0
                        max_h = 5.5 if current_orientation == "landscape" else 7.5
                        p_img = doc.add_paragraph(style="Caption")
                        p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        p_img.paragraph_format.keep_with_next = bool(alt_text)
                        p_img.paragraph_format.widow_control = True
                        if svg_path:
                            from multiwriter.docx_engine.svg_vector import (
                                embed_svg_blip_in_docx_run,
                                rasterize_svg_to_png,
                            )

                            if primary_path.lower().endswith(".png"):
                                png_fallback = primary_path
                            else:
                                svg_counter += 1
                                png_fallback = os.path.join(svg_tmp_ctx.name, f"md_svg_{svg_counter}.png")
                                if not rasterize_svg_to_png(svg_path, png_fallback, dpi=600):
                                    png_fallback = ""
                            if png_fallback and os.path.isfile(png_fallback):
                                fit_w, _ = _fit_docx_image_dimensions_in(png_fallback, max_w_in=max_w, max_h_in=max_h)
                                embedded_ok = embed_svg_blip_in_docx_run(
                                    p_img.add_run(), svg_path, png_fallback, fit_w
                                )
                                if not embedded_ok:
                                    p_img.add_run().add_picture(png_fallback, width=Inches(fit_w))
                                    embedded_ok = True
                        else:
                            fit_w, _ = _fit_docx_image_dimensions_in(primary_path, max_w_in=max_w, max_h_in=max_h)
                            p_img.add_run().add_picture(primary_path, width=Inches(fit_w))
                            embedded_ok = True

                        if embedded_ok and alt_text:
                            p_cap = doc.add_paragraph(style="Caption")
                            p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            p_cap.paragraph_format.widow_control = True
                            r_cap = p_cap.add_run(alt_text)
                            r_cap.font.name = "Georgia"
                            r_cap.font.size = Pt(9.5)
                            r_cap.italic = True
                        if embedded_ok:
                            has_section_md_content = True
                            continue

                pending_caption = None
                h_match = _MD_HEADING_LINE_RE.match(stripped)
                if h_match:
                    h_lvl = min(6, max(1, len(h_match.group(1))))
                    vis_h, exp_anc = _extract_heading_and_anchor(h_match.group(2))
                    p = doc.add_heading(level=h_lvl)
                    p.paragraph_format.keep_with_next = True
                    cls._add_styled_runs(p, vis_h, is_heading=True, rev_state=rev_state)
                    _wrap_heading_bookmark(p, exp_anc if exp_anc else _slugify_heading(vis_h))
                    has_section_md_content = True
                elif stripped.startswith("> "):
                    p = doc.add_paragraph()
                    p.paragraph_format.left_indent = Inches(0.5)
                    cls._add_styled_runs(p, stripped[2:], rev_state=rev_state)
                    for r in p.runs:
                        r.italic = True
                    has_section_md_content = True
                elif stripped.startswith("- ") or stripped.startswith("* "):
                    p = doc.add_paragraph(style="List Bullet")
                    cls._add_styled_runs(p, stripped[2:], rev_state=rev_state)
                    has_section_md_content = True
                elif re.match(r"^\d+\.\s", stripped):
                    p = doc.add_paragraph(style="List Number")
                    cls._add_styled_runs(p, re.sub(r"^\d+\.\s", "", stripped), rev_state=rev_state)
                    has_section_md_content = True
                elif stripped in ("---pagebreak---", "<!-- pagebreak -->", "***pagebreak***"):
                    doc.add_page_break()
                    has_section_md_content = True
                else:
                    p = doc.add_paragraph()
                    p.paragraph_format.line_spacing = 1.15
                    cls._add_styled_runs(p, stripped, rev_state=rev_state)
                    has_section_md_content = True

            if in_code_block and code_lines:
                if code_lang.strip().lower() == "mermaid":
                    _embed_mermaid_block("\n".join(code_lines), pending_caption)
                else:
                    cls._add_docx_code_block(doc, "\n".join(code_lines), code_lang)

            if (in_math_block or in_math_env) and math_lines:
                _add_display_math_block("\n".join(math_lines))

            if in_table:
                _flush_table()

            # Emit any remaining unanchored explicit track_changes as native <w:ins>/<w:del>
            for tc in pending_revisions:
                if tc["placed"]:
                    continue
                tc["placed"] = True
                p_tc = doc.add_paragraph()
                rpr_xml = '<w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/><w:sz w:val="22"/></w:rPr>'
                ra = html.escape(_xml_safe_text(tc["author"]), quote=True)
                rd = html.escape(_xml_safe_text(tc["date"]), quote=True)
                if tc["type"] == "del":
                    rid = rev_state["rev_counter"][0]
                    rev_state["rev_counter"][0] += 1
                    esc = html.escape(_xml_safe_text(tc["text"] or tc["old"]), quote=False)
                    p_tc._p.append(
                        parse_xml(
                            f'<w:del {nsdecls("w")} w:id="{rid}" w:author="{ra}" w:date="{rd}">'
                            f'<w:r>{rpr_xml}<w:delText xml:space="preserve">{esc}</w:delText></w:r></w:del>'
                        )
                    )
                elif tc["type"] == "replace":
                    rid1 = rev_state["rev_counter"][0]
                    rev_state["rev_counter"][0] += 1
                    rid2 = rev_state["rev_counter"][0]
                    rev_state["rev_counter"][0] += 1
                    esc_o = html.escape(_xml_safe_text(tc["old"]), quote=False)
                    esc_n = html.escape(_xml_safe_text(tc["new"] or tc["text"]), quote=False)
                    p_tc._p.append(
                        parse_xml(
                            f'<w:del {nsdecls("w")} w:id="{rid1}" w:author="{ra}" w:date="{rd}">'
                            f'<w:r>{rpr_xml}<w:delText xml:space="preserve">{esc_o}</w:delText></w:r></w:del>'
                        )
                    )
                    p_tc._p.append(
                        parse_xml(
                            f'<w:ins {nsdecls("w")} w:id="{rid2}" w:author="{ra}" w:date="{rd}">'
                            f'<w:r>{rpr_xml}<w:t xml:space="preserve">{esc_n}</w:t></w:r></w:ins>'
                        )
                    )
                else:
                    rid = rev_state["rev_counter"][0]
                    rev_state["rev_counter"][0] += 1
                    esc = html.escape(_xml_safe_text(tc["text"] or tc["new"]), quote=False)
                    p_tc._p.append(
                        parse_xml(
                            f'<w:ins {nsdecls("w")} w:id="{rid}" w:author="{ra}" w:date="{rd}">'
                            f'<w:r>{rpr_xml}<w:t xml:space="preserve">{esc}</w:t></w:r></w:ins>'
                        )
                    )

            # Place any unanchored explicit comments cleanly in Caption-styled paragraph so body font stays pure
            unplaced_comments = [c for c in pending_explicit_comments if not c["placed"]]
            if unplaced_comments:
                p_cm = doc.add_paragraph(style="Caption")
                for c_entry in unplaced_comments:
                    c_entry["placed"] = True
                    cid = c_entry["id"]
                    anchor_lbl = c_entry["anchor"] or title
                    p_cm._p.append(parse_xml(f'<w:commentRangeStart {nsdecls("w")} w:id="{cid}"/>'))
                    r_anc = p_cm.add_run(anchor_lbl)
                    r_anc.font.name = "Georgia"
                    r_anc.font.size = Pt(10)
                    r_anc.italic = True
                    p_cm._p.append(parse_xml(f'<w:commentRangeEnd {nsdecls("w")} w:id="{cid}"/>'))
                    p_cm._p.append(
                        parse_xml(f'<w:r {nsdecls("w")}><w:commentReference w:id="{cid}"/></w:r>')
                    )

            if bibliography:
                doc.add_page_break()
                p_ref_head = doc.add_heading(level=1)
                p_ref_head.paragraph_format.keep_with_next = True
                p_ref_head.add_run("References")
                for ref_line in bibliography.split("\n"):
                    if ref_line.strip():
                        p_ref = doc.add_paragraph()
                        p_ref.paragraph_format.left_indent = Inches(0.5)
                        p_ref.paragraph_format.first_line_indent = Inches(-0.5)
                        cls._add_styled_runs(p_ref, ref_line.strip(), rev_state=rev_state)

            # Attach genuine word/comments.xml OPC part (auto-wires [Content_Types].xml & word/_rels/document.xml.rels)
            if comments_registry:
                from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
                from docx.opc.packuri import PackURI
                from docx.opc.part import Part

                comments_bytes = cls._build_ooxml_comments_xml(comments_registry).encode("utf-8")
                comments_part = Part(
                    PackURI("/word/comments.xml"),
                    CT.WML_COMMENTS,
                    comments_bytes,
                    doc.part.package,
                )
                doc.part.relate_to(comments_part, RT.COMMENTS)

            # Atomic verify-before-overwrite: serialize to BytesIO, verify ZIP/XML integrity, then atomic_write_bytes
            out_buf = io.BytesIO()
            doc.save(out_buf)
            docx_payload = out_buf.getvalue()
            cls._verify_docx_bytes(docx_payload)
            atomic_write_bytes(output_path, docx_payload)
        finally:
            try:
                svg_tmp_ctx.cleanup()
            except OSError as exc:
                log_suppressed(_logger, "Failed cleaning up temporary Markdown SVG PNG directory", exc)

    @classmethod
    def _add_docx_code_block(cls, doc, code_text: str, raw_lang: str = "") -> None:
        """Renders a shaded, left-accented, syntax-highlighted code box via python-docx."""
        from docx.shared import Pt, Inches, RGBColor
        from docx.enum.table import WD_TABLE_ALIGNMENT
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn

        # Render code inside a 1x1 borderless <w:tbl> with <w:cantSplit/> and a 3 pt (sz=24 eighth-pts) left accent bar
        tbl = doc.add_table(rows=1, cols=1)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        tbl._tbl.tblPr.append(
            parse_xml(
                f'<w:tblBorders {nsdecls("w")}>'
                '<w:top w:val="none"/><w:left w:val="none"/>'
                '<w:bottom w:val="none"/><w:right w:val="none"/>'
                '<w:insideH w:val="none"/><w:insideV w:val="none"/>'
                "</w:tblBorders>"
            )
        )
        tbl.rows[0]._tr.get_or_add_trPr().append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))

        cell = tbl.rows[0].cells[0]
        cell.width = Inches(6.5)
        tcPr = cell._tc.get_or_add_tcPr()
        tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="F1F5F9"/>'))
        tcPr.append(
            parse_xml(
                f'<w:tcBorders {nsdecls("w")}>'
                '<w:left w:val="single" w:sz="24" w:space="0" w:color="0284C7"/>'
                '<w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                '<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                "</w:tcBorders>"
            )
        )
        tcPr.append(
            parse_xml(
                f'<w:tcMar {nsdecls("w")}>'
                '<w:top w:w="100" w:type="dxa"/><w:bottom w:w="100" w:type="dxa"/>'
                '<w:left w:w="160" w:type="dxa"/><w:right w:w="140" w:type="dxa"/>'
                "</w:tcMar>"
            )
        )

        norm_lang = normalize_language(raw_lang)
        badge = format_language_badge(raw_lang)
        if badge:
            p_badge = cell.paragraphs[0]
            p_badge.paragraph_format.space_before = Pt(0)
            p_badge.paragraph_format.space_after = Pt(3)
            r_badge = p_badge.add_run(badge)
            r_badge.font.name = "Consolas"
            r_badge.font.size = Pt(7.5)
            r_badge.bold = True
            r_badge.font.color.rgb = RGBColor(0x02, 0x84, 0xC7)
            p_code = cell.add_paragraph()
        else:
            p_code = cell.paragraphs[0]

        p_code.paragraph_format.space_before = Pt(0)
        p_code.paragraph_format.space_after = Pt(0)
        p_code.paragraph_format.line_spacing = 1.15

        # Emit one Word run per lexical token at strict 10 pt monospace (w:sz="20", w:szCs="20"), preserving spaces.
        # Build elements directly inside p_code._p via lxml SubElement to avoid cross-document namespace reconciliation.
        from lxml import etree as _lxml_et

        code_sz_val = str(int(round(CODE_BLOCK_FONT_SIZE_PT * 2)))
        tokens = [("plain", code_text)] if len(code_text) > 32768 else tokenize_code(code_text, norm_lang)
        sub_el = _lxml_et.SubElement
        r_tag = qn("w:r")
        rpr_tag = qn("w:rPr")
        rfonts_tag = qn("w:rFonts")
        color_tag = qn("w:color")
        sz_tag = qn("w:sz")
        szcs_tag = qn("w:szCs")
        b_tag = qn("w:b")
        i_tag = qn("w:i")
        t_tag = qn("w:t")
        br_tag = qn("w:br")
        val_attr = qn("w:val")
        sp_attr = "{http://www.w3.org/XML/1998/namespace}space"
        font_attrs = {qn(f"w:{a}"): "Consolas" for a in ("ascii", "hAnsi", "cs", "eastAsia")}
        p_node = p_code._p

        for tok_type, tok_text in tokens:
            hex_rgb, is_bold, is_italic = LIGHT_PALETTE.get(tok_type, LIGHT_PALETTE["plain"])
            clean_tok = _xml_safe_text(tok_text)
            if not clean_tok:
                continue
            r_node = sub_el(p_node, r_tag)
            rpr_node = sub_el(r_node, rpr_tag)
            sub_el(rpr_node, rfonts_tag, font_attrs)
            sub_el(rpr_node, color_tag, {val_attr: hex_rgb})
            sub_el(rpr_node, sz_tag, {val_attr: code_sz_val})
            sub_el(rpr_node, szcs_tag, {val_attr: code_sz_val})
            if is_bold:
                sub_el(rpr_node, b_tag)
            if is_italic:
                sub_el(rpr_node, i_tag)
            if "\n" in clean_tok:
                parts = clean_tok.split("\n")
                last_idx = len(parts) - 1
                for idx_part, seg in enumerate(parts):
                    if seg:
                        t_node = sub_el(r_node, t_tag)
                        t_node.set(sp_attr, "preserve")
                        t_node.text = seg
                    if idx_part < last_idx:
                        sub_el(r_node, br_tag)
            else:
                t_node = sub_el(r_node, t_tag)
                t_node.set(sp_attr, "preserve")
                t_node.text = clean_tok

    @classmethod
    def _add_styled_runs(
        cls,
        paragraph,
        text: str,
        *,
        is_heading: bool = False,
        rev_state: Optional[Dict[str, Any]] = None,
    ):
        from docx.shared import Pt, RGBColor
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        work = _xml_safe_text(text)
        tc_placeholders: Dict[str, List[Any]] = {}
        anchored_comments_in_line: List[Tuple[str, int]] = []
        w_ns = cls._W_NS

        rpr_body_xml = (
            '<w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/></w:rPr>'
            if is_heading
            else '<w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/><w:sz w:val="22"/></w:rPr>'
        )

        def _make_ins_el(ins_txt: str, rev_author: Optional[str] = None, rev_date: Optional[str] = None):
            rid = 0
            ra = "Author"
            rd = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if rev_state is not None:
                rid = rev_state["rev_counter"][0]
                rev_state["rev_counter"][0] += 1
                ra = rev_author or rev_state["author"]
                rd = rev_date or rev_state["date"]
            esc_a = html.escape(_xml_safe_text(ra), quote=True)
            esc_d = html.escape(_xml_safe_text(rd), quote=True)
            esc_t = html.escape(_xml_safe_text(ins_txt), quote=False)
            return parse_xml(
                f'<w:ins {nsdecls("w")} w:id="{rid}" w:author="{esc_a}" w:date="{esc_d}">'
                f'<w:r>{rpr_body_xml}<w:t xml:space="preserve">{esc_t}</w:t></w:r></w:ins>'
            )

        def _make_del_el(del_txt: str, rev_author: Optional[str] = None, rev_date: Optional[str] = None):
            rid = 0
            ra = "Author"
            rd = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if rev_state is not None:
                rid = rev_state["rev_counter"][0]
                rev_state["rev_counter"][0] += 1
                ra = rev_author or rev_state["author"]
                rd = rev_date or rev_state["date"]
            esc_a = html.escape(_xml_safe_text(ra), quote=True)
            esc_d = html.escape(_xml_safe_text(rd), quote=True)
            esc_t = html.escape(_xml_safe_text(del_txt), quote=False)
            return parse_xml(
                f'<w:del {nsdecls("w")} w:id="{rid}" w:author="{esc_a}" w:date="{esc_d}">'
                f'<w:r>{rpr_body_xml}<w:delText xml:space="preserve">{esc_t}</w:delText></w:r></w:del>'
            )

        def _attach_inline_comment(c_author: Optional[str], c_text: str) -> None:
            if rev_state is None:
                return
            cid = rev_state["register_comment"](c_text, c_author=c_author)
            rev_state["comments_registry"][cid]["placed"] = True
            p_el = paragraph._p
            prev_target = None
            for ch in reversed(list(p_el)):
                if ch.tag in (f"{w_ns}r", f"{w_ns}ins", f"{w_ns}del"):
                    prev_target = ch
                    break
            c_start = parse_xml(f'<w:commentRangeStart {nsdecls("w")} w:id="{cid}"/>')
            c_end = parse_xml(f'<w:commentRangeEnd {nsdecls("w")} w:id="{cid}"/>')
            c_ref = parse_xml(f'<w:r {nsdecls("w")}><w:commentReference w:id="{cid}"/></w:r>')
            if prev_target is not None:
                idx_prev = list(p_el).index(prev_target)
                p_el.insert(idx_prev, c_start)
                p_el.append(c_end)
                p_el.append(c_ref)
            else:
                p_el.append(c_start)
                p_el.append(c_end)
                p_el.append(c_ref)

        if rev_state is not None:
            for idx_tc, tc in enumerate(rev_state["pending_revisions"]):
                if not tc["placed"] and tc["anchor"] and tc["anchor"] in work:
                    tc["placed"] = True
                    placeholder = f"%%MW_TC_{idx_tc}%%"
                    if tc["type"] == "del":
                        tc_placeholders[placeholder] = [
                            _make_del_el(tc["text"] or tc["anchor"], tc["author"], tc["date"])
                        ]
                        work = work.replace(tc["anchor"], placeholder, 1)
                    elif tc["type"] == "replace":
                        tc_placeholders[placeholder] = [
                            _make_del_el(tc["old"] or tc["anchor"], tc["author"], tc["date"]),
                            _make_ins_el(tc["new"] or tc["text"], tc["author"], tc["date"]),
                        ]
                        work = work.replace(tc["anchor"], placeholder, 1)
                    else:
                        tc_placeholders[placeholder] = [
                            _make_ins_el(tc["text"] or tc["new"], tc["author"], tc["date"])
                        ]
                        work = work.replace(tc["anchor"], f"{tc['anchor']}{placeholder}", 1)

            for c_entry in rev_state["pending_explicit_comments"]:
                if not c_entry["placed"] and c_entry["anchor"] and c_entry["anchor"] in work:
                    c_entry["placed"] = True
                    anchored_comments_in_line.append((c_entry["anchor"], c_entry["id"]))

        def _emit_plain_run(seg: str) -> None:
            if not seg:
                return
            for anc_txt, cid in list(anchored_comments_in_line):
                if anc_txt in seg:
                    before, after = seg.split(anc_txt, 1)
                    anchored_comments_in_line.remove((anc_txt, cid))
                    if before:
                        _emit_plain_run(before)
                    paragraph._p.append(parse_xml(f'<w:commentRangeStart {nsdecls("w")} w:id="{cid}"/>'))
                    r_a = paragraph.add_run(anc_txt)
                    r_a.font.name = "Georgia"
                    if not is_heading:
                        r_a.font.size = Pt(11)
                    paragraph._p.append(parse_xml(f'<w:commentRangeEnd {nsdecls("w")} w:id="{cid}"/>'))
                    paragraph._p.append(
                        parse_xml(f'<w:r {nsdecls("w")}><w:commentReference w:id="{cid}"/></w:r>')
                    )
                    if after:
                        _emit_plain_run(after)
                    return
            r = paragraph.add_run(seg)
            r.font.name = "Georgia"
            if not is_heading:
                r.font.size = Pt(11)

        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        def _append_docx_hyperlink(
            label_text: str,
            *,
            r_id: Optional[str] = None,
            anchor: Optional[str] = None,
        ) -> None:
            hl = OxmlElement("w:hyperlink")
            if r_id:
                hl.set(qn("r:id"), r_id)
            elif anchor:
                hl.set(qn("w:anchor"), anchor)
            hl.set(qn("w:history"), "1")

            for sub_tok in _LINK_LABEL_INLINE_RE.split(label_text or ""):
                if not sub_tok:
                    continue
                is_c = False
                is_b = False
                is_i = False
                is_s = False
                txt_piece = sub_tok
                if sub_tok.startswith("`") and sub_tok.endswith("`") and len(sub_tok) > 2:
                    is_c = True
                    txt_piece = sub_tok[1:-1]
                elif sub_tok.startswith("***") and sub_tok.endswith("***") and len(sub_tok) > 6:
                    is_b = True
                    is_i = True
                    txt_piece = sub_tok[3:-3]
                elif sub_tok.startswith("**") and sub_tok.endswith("**") and len(sub_tok) > 4:
                    is_b = True
                    txt_piece = sub_tok[2:-2]
                elif sub_tok.startswith("*") and sub_tok.endswith("*") and len(sub_tok) > 2:
                    is_i = True
                    txt_piece = sub_tok[1:-1]
                elif sub_tok.startswith("~~") and sub_tok.endswith("~~") and len(sub_tok) > 4:
                    is_s = True
                    txt_piece = sub_tok[2:-2]

                r_el = OxmlElement("w:r")
                rPr = OxmlElement("w:rPr")
                rFonts = OxmlElement("w:rFonts")
                fname = "Consolas" if is_c else "Georgia"
                rFonts.set(qn("w:ascii"), fname)
                rFonts.set(qn("w:hAnsi"), fname)
                rFonts.set(qn("w:cs"), fname)
                rPr.append(rFonts)
                if is_b:
                    rPr.append(OxmlElement("w:b"))
                if is_i:
                    rPr.append(OxmlElement("w:i"))
                if is_s:
                    rPr.append(OxmlElement("w:strike"))
                col_el = OxmlElement("w:color")
                col_el.set(qn("w:val"), _HYPERLINK_COLOR_HEX)
                rPr.append(col_el)
                u_el = OxmlElement("w:u")
                u_el.set(qn("w:val"), "single")
                rPr.append(u_el)
                if is_c:
                    shd_el = OxmlElement("w:shd")
                    shd_el.set(qn("w:val"), "clear")
                    shd_el.set(qn("w:fill"), "F1F5F9")
                    rPr.append(shd_el)
                if not is_heading:
                    sz_val = str(int(round((CODE_BLOCK_FONT_SIZE_PT if is_c else 11.0) * 2)))
                    sz_el = OxmlElement("w:sz")
                    sz_el.set(qn("w:val"), sz_val)
                    rPr.append(sz_el)
                    sz_cs = OxmlElement("w:szCs")
                    sz_cs.set(qn("w:val"), sz_val)
                    rPr.append(sz_cs)
                r_el.append(rPr)
                t_el = OxmlElement("w:t")
                t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                t_el.text = _xml_safe_text(txt_piece)
                r_el.append(t_el)
                hl.append(r_el)
            paragraph._p.append(hl)

        def _emit_link_or_plain(label_text: str, raw_target: str) -> None:
            kind, norm_target = _classify_markdown_link_target(raw_target)
            if kind == "external":
                r_id = paragraph.part.relate_to(norm_target, RT.HYPERLINK, is_external=True)
                _append_docx_hyperlink(label_text, r_id=r_id)
            elif kind == "internal":
                bm_target = _sanitize_docx_bookmark(norm_target)
                _append_docx_hyperlink(label_text, anchor=bm_target)
            else:
                _emit_plain_run(label_text)

        # Match CriticMarkup, inline comments, inline `code`, inline $math$ / \(math\), Markdown links & autolinks in O(N) time
        tokens = _tokenize_docx_inline_linear(work, include_footnotes=False)
        for token in tokens:
            if not token:
                continue
            inline_math_inner = _extract_inline_math_inner(token)
            if token in tc_placeholders:
                for el in tc_placeholders[token]:
                    paragraph._p.append(el)
            elif token.startswith("{++") and token.endswith("++}"):
                paragraph._p.append(_make_ins_el(token[3:-3]))
            elif token.startswith("{--") and token.endswith("--}"):
                paragraph._p.append(_make_del_el(token[3:-3]))
            elif token.startswith("{~~") and token.endswith("~~}") and "~>" in token:
                old_s, new_s = token[3:-3].split("~>", 1)
                paragraph._p.append(_make_del_el(old_s))
                paragraph._p.append(_make_ins_el(new_s))
            elif token.startswith("{>>") and token.endswith("<<}"):
                def_auth = rev_state["author"] if rev_state is not None else "Reviewer"
                c_auth, c_txt = _parse_critic_comment(token[3:-3], default_author=def_auth)
                _attach_inline_comment(c_auth, c_txt)
            elif token.startswith("[^comment:") and token.endswith("]"):
                c_txt = token[len("[^comment:") : -1].strip()
                _attach_inline_comment(None, c_txt)
            elif token.startswith("`") and token.endswith("`") and len(token) > 2:
                r = paragraph.add_run(token[1:-1])
                r.font.name = "Consolas"
                if not is_heading:
                    r.font.size = Pt(CODE_BLOCK_FONT_SIZE_PT)
                r.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
                rPr = r._r.get_or_add_rPr()
                rPr.append(
                    parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="F1F5F9"/>')
                )
            elif inline_math_inner is not None and latex_inline_to_omml is not None:
                om_el = None
                try:
                    om_el = latex_inline_to_omml(inline_math_inner)
                except Exception as exc:
                    log_suppressed(_logger, f"Inline OMML conversion failed for {inline_math_inner!r}", exc)
                    om_el = None
                if om_el is not None:
                    paragraph._p.append(parse_xml(_serialize_omml_elem(om_el)))
                else:
                    _emit_plain_run(token)
            elif token.startswith("[") and "](" in token and token.endswith(")"):
                parsed_lnk = _parse_md_link_token(token)
                if parsed_lnk is not None:
                    _emit_link_or_plain(parsed_lnk[0], parsed_lnk[1])
                else:
                    _emit_plain_run(token)
            elif token.startswith("<") and token.endswith(">") and ":" in token:
                inner_u = token[1:-1].strip()
                kind, norm_u = _classify_markdown_link_target(inner_u)
                if kind == "external":
                    disp_lbl = norm_u[7:] if norm_u.lower().startswith("mailto:") else norm_u
                    _emit_link_or_plain(disp_lbl, norm_u)
                else:
                    _emit_plain_run(inner_u)
            elif token.lower().startswith(("http://", "https://")):
                url_core, trail_punct = _split_bare_url_trailing_punct(token)
                _emit_link_or_plain(url_core, url_core)
                if trail_punct:
                    _emit_plain_run(trail_punct)
            elif token.startswith("***") and token.endswith("***") and len(token) > 6:
                r = paragraph.add_run(token[3:-3])
                r.font.name = "Georgia"
                if not is_heading:
                    r.font.size = Pt(11)
                r.bold = True
                r.italic = True
            elif token.startswith("**") and token.endswith("**") and len(token) > 4:
                r = paragraph.add_run(token[2:-2])
                r.font.name = "Georgia"
                if not is_heading:
                    r.font.size = Pt(11)
                r.bold = True
            elif token.startswith("*") and token.endswith("*") and len(token) > 2:
                r = paragraph.add_run(token[1:-1])
                r.font.name = "Georgia"
                if not is_heading:
                    r.font.size = Pt(11)
                r.italic = True
            elif token.startswith("__") and token.endswith("__") and len(token) > 4:
                r = paragraph.add_run(token[2:-2])
                r.font.name = "Georgia"
                if not is_heading:
                    r.font.size = Pt(11)
                r.underline = True
            elif token.startswith("~~") and token.endswith("~~") and len(token) > 4:
                r = paragraph.add_run(token[2:-2])
                r.font.name = "Georgia"
                if not is_heading:
                    r.font.size = Pt(11)
                r.font.strike = True
            else:
                _emit_plain_run(token)

    @classmethod
    def _normalize_margins_twips(cls, page_margins_in: Optional[Any]) -> Dict[str, int]:
        # OOXML measures page margins in twips (1440 dxa/in); clamp to [0.125 in, 3.0 in] for valid geometry
        default_twips = 1440  # 1.0 inch
        margins = {"top": default_twips, "right": default_twips, "bottom": default_twips, "left": default_twips}
        if page_margins_in is None:
            return margins

        def _clamp_in(val: Any) -> int:
            try:
                f = float(val)
                if not math.isfinite(f):
                    return default_twips
                return max(180, min(4320, int(round(f * 1440.0))))
            except (TypeError, ValueError):
                return default_twips

        if isinstance(page_margins_in, (int, float)) and not isinstance(page_margins_in, bool):
            tw = _clamp_in(page_margins_in)
            return {"top": tw, "right": tw, "bottom": tw, "left": tw}
        if isinstance(page_margins_in, dict):
            for side in ("top", "right", "bottom", "left"):
                if side in page_margins_in and page_margins_in[side] is not None:
                    margins[side] = _clamp_in(page_margins_in[side])
        return margins

    @classmethod
    def _build_ooxml_styles_xml(cls) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">\n'
            '  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">\n'
            '    <w:name w:val="Normal"/>\n'
            '    <w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/><w:sz w:val="22"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Title">\n'
            '    <w:name w:val="Title"/><w:basedOn w:val="Normal"/>\n'
            '    <w:rPr><w:b/><w:sz w:val="48"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Subtitle">\n'
            '    <w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/>\n'
            '    <w:rPr><w:i/><w:sz w:val="26"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Caption">\n'
            '    <w:name w:val="Caption"/><w:basedOn w:val="Normal"/>\n'
            '    <w:rPr><w:i/><w:sz w:val="19"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Heading1">\n'
            '    <w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>\n'
            '    <w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/></w:pPr>\n'
            '    <w:rPr><w:b/><w:color w:val="1E3A8A"/><w:sz w:val="40"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Heading2">\n'
            '    <w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>\n'
            '    <w:pPr><w:keepNext/><w:spacing w:before="200" w:after="80"/></w:pPr>\n'
            '    <w:rPr><w:b/><w:color w:val="1E40AF"/><w:sz w:val="32"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Heading3">\n'
            '    <w:name w:val="heading 3"/><w:basedOn w:val="Normal"/>\n'
            '    <w:pPr><w:keepNext/><w:spacing w:before="160" w:after="60"/></w:pPr>\n'
            '    <w:rPr><w:b/><w:color w:val="3B82F6"/><w:sz w:val="26"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Heading4">\n'
            '    <w:name w:val="heading 4"/><w:basedOn w:val="Normal"/>\n'
            '    <w:pPr><w:keepNext/><w:spacing w:before="140" w:after="40"/></w:pPr>\n'
            '    <w:rPr><w:b/><w:color w:val="334155"/><w:sz w:val="24"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Heading5">\n'
            '    <w:name w:val="heading 5"/><w:basedOn w:val="Normal"/>\n'
            '    <w:pPr><w:keepNext/><w:spacing w:before="120" w:after="40"/></w:pPr>\n'
            '    <w:rPr><w:b/><w:color w:val="475569"/><w:sz w:val="22"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="Heading6">\n'
            '    <w:name w:val="heading 6"/><w:basedOn w:val="Normal"/>\n'
            '    <w:pPr><w:keepNext/><w:spacing w:before="120" w:after="40"/></w:pPr>\n'
            '    <w:rPr><w:b/><w:color w:val="475569"/><w:sz w:val="22"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="table" w:default="1" w:styleId="TableGrid">\n'
            '    <w:name w:val="Table Grid"/>\n'
            '  </w:style>\n'
            '  <w:style w:type="character" w:styleId="CommentReference">\n'
            '    <w:name w:val="annotation reference"/><w:rPr><w:sz w:val="16"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="CommentText">\n'
            '    <w:name w:val="annotation text"/><w:basedOn w:val="Normal"/>\n'
            '    <w:rPr><w:sz w:val="20"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="character" w:styleId="FootnoteReference">\n'
            '    <w:name w:val="footnote reference"/><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="FootnoteText">\n'
            '    <w:name w:val="footnote text"/><w:basedOn w:val="Normal"/>\n'
            '    <w:rPr><w:sz w:val="20"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="paragraph" w:styleId="CodeBlock">\n'
            '    <w:name w:val="CodeBlock"/><w:basedOn w:val="Normal"/>\n'
            '    <w:pPr><w:spacing w:before="40" w:after="40" w:line="276" w:lineRule="auto"/></w:pPr>\n'
            '    <w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>\n'
            '  </w:style>\n'
            '  <w:style w:type="character" w:styleId="CodeInline">\n'
            '    <w:name w:val="CodeInline"/>\n'
            '    <w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:sz w:val="20"/><w:szCs w:val="20"/><w:shd w:val="clear" w:fill="F1F5F9"/></w:rPr>\n'
            '  </w:style>\n'
            '</w:styles>'
        )

    @classmethod
    def _build_header_footer_xml(cls, root_tag: str, template: str, title: str, author: str) -> str:
        """Builds a valid ISO/IEC 29500 `w:hdr` or `w:ftr` XML part supporting {PAGE}/{NUMPAGES} fields."""
        today_str = datetime.date.today().strftime("%B %d, %Y")
        expanded = _xml_safe_text(
            str(template or "")
            .replace("{TITLE}", _xml_safe_text(title))
            .replace("{AUTHOR}", _xml_safe_text(author))
            .replace("{DATE}", today_str)
        )
        run_parts: List[str] = []
        tokens = re.split(r"(\{PAGE\}|\{NUMPAGES\})", expanded)
        for tok in tokens:
            if not tok:
                continue
            if tok == "{PAGE}":
                run_parts.append(
                    '<w:fldSimple w:instr=" PAGE "><w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:t>1</w:t></w:r></w:fldSimple>'
                )
            elif tok == "{NUMPAGES}":
                run_parts.append(
                    '<w:fldSimple w:instr=" NUMPAGES "><w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:t>1</w:t></w:r></w:fldSimple>'
                )
            else:
                run_parts.append(
                    '<w:r><w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/>'
                    '<w:sz w:val="18"/><w:color w:val="475569"/></w:rPr>'
                    f'<w:t xml:space="preserve">{html.escape(tok)}</w:t></w:r>'
                )
        jc = "right" if root_tag == "hdr" else "center"
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<w:{root_tag} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            f'  <w:p><w:pPr><w:jc w:val="{jc}"/></w:pPr>{"".join(run_parts)}</w:p>\n'
            f'</w:{root_tag}>'
        )

    @classmethod
    def _export_via_pure_docx(
        cls,
        markdown_text: str,
        output_path: str,
        title: str,
        author: str,
        bibliography: Optional[str],
        comments: Optional[List[Dict[str, Any]]] = None,
        track_changes: Optional[List[Dict[str, Any]]] = None,
        footnotes: Optional[Dict[str, str]] = None,
        page_margins_in: Optional[Any] = None,
        header_text: Optional[str] = None,
        footer_text: Optional[str] = None,
        base_dir: Optional[str] = None,
    ) -> str:
        """
        Pure-Python ISO/IEC 29500 OOXML generator creating valid `.docx` archives with
        native `<w:ins>`/`<w:del>` Track Changes, `word/comments.xml`, `word/footnotes.xml`,
        `word/header1.xml`, `word/footer1.xml`, `word/styles.xml`, custom margins, and
        consistent `[Content_Types].xml` & `_rels` parts (zero Word/LibreOffice repair warnings).
        """
        if not output_path or not str(output_path).strip():
            raise ValueError("Output path must not be empty.")
        if os.path.isdir(output_path):
            raise ValueError(f"Output path is a directory: {output_path!r}")
        if not output_path.lower().endswith(".docx"):
            output_path += ".docx"

        markdown_text = _xml_safe_text(markdown_text)
        title = _xml_safe_text(title)
        author = _xml_safe_text(author)
        bibliography = _xml_safe_text(bibliography) if bibliography is not None else None
        header_text = _xml_safe_text(header_text) if header_text is not None else None
        footer_text = _xml_safe_text(footer_text) if footer_text is not None else None

        now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        default_initials = "".join(w[0].upper() for w in (author or "A").split()[:2]) or "AU"

        # 1. Extract inline footnote definitions and merge explicit footnotes
        cleaned_body, inline_fns, inline_ends = cls.extract_footnotes_and_endnotes(markdown_text or "")
        all_footnotes_raw: Dict[str, str] = {}
        all_footnotes_raw.update(inline_fns)
        all_footnotes_raw.update(inline_ends)
        if isinstance(footnotes, dict):
            for k, v in footnotes.items():
                all_footnotes_raw[str(k)] = str(v)
        elif isinstance(footnotes, list):
            for idx, v in enumerate(footnotes, 1):
                all_footnotes_raw[str(idx)] = str(v)

        fn_label_to_id: Dict[str, int] = {}
        fn_id_to_text: Dict[int, str] = {}
        referenced_fn_ids = set()
        next_fn_id = 1
        for label, ftxt in all_footnotes_raw.items():
            fn_label_to_id[str(label)] = next_fn_id
            fn_id_to_text[next_fn_id] = str(ftxt)
            next_fn_id += 1

        # 2. Prepare comments registry (explicit + inline [^comment: ...])
        comments_registry: List[Dict[str, Any]] = []
        pending_explicit_comments: List[Dict[str, Any]] = []
        next_comment_id = 0

        def _register_comment(text_val: str, c_author: Optional[str] = None,
                              initials: Optional[str] = None, date_val: Optional[str] = None,
                              anchor: str = "") -> int:
            nonlocal next_comment_id
            cid = next_comment_id
            next_comment_id += 1
            auth = (c_author or author or "Reviewer").strip()
            init = (initials or "".join(w[0].upper() for w in auth.split()[:2]) or default_initials)
            entry = {
                "id": cid,
                "author": auth,
                "initials": init,
                "date": date_val or now_iso,
                "text": str(text_val),
                "anchor": str(anchor or ""),
                "placed": False,
            }
            comments_registry.append(entry)
            return cid

        for raw_c in (comments or []):
            if isinstance(raw_c, str):
                cid = _register_comment(raw_c)
            elif isinstance(raw_c, dict):
                anchor_val = (
                    raw_c.get("anchor")
                    or raw_c.get("quoted_text")
                    or raw_c.get("quote")
                    or ""
                )
                cid = _register_comment(
                    raw_c.get("text", ""),
                    c_author=raw_c.get("author"),
                    initials=raw_c.get("initials"),
                    date_val=raw_c.get("date"),
                    anchor=str(anchor_val),
                )
            else:
                continue
            pending_explicit_comments.append(comments_registry[cid])

        # 3. Track Changes revision ID counter & explicit track_changes list
        rev_counter = [0]

        def _next_rev_id() -> int:
            val = rev_counter[0]
            rev_counter[0] += 1
            return val

        pending_revisions: List[Dict[str, Any]] = []
        for raw_tc in (track_changes or []):
            if isinstance(raw_tc, dict):
                pending_revisions.append({
                    "type": str(raw_tc.get("type", "ins")).lower(),
                    "text": str(raw_tc.get("text", "")),
                    "old": str(raw_tc.get("old", "")),
                    "new": str(raw_tc.get("new", "")),
                    "author": str(raw_tc.get("author") or author or "Author"),
                    "date": str(raw_tc.get("date") or now_iso),
                    "anchor": str(raw_tc.get("anchor") or ""),
                    "placed": False,
                })

        # Helpers to emit runs, <w:ins>, <w:del>, comment ranges, footnote refs
        # Note: OOXML w:sz uses half-points (size_pt * 2); w:ins/w:del require unique monotonic w:id attributes.
        def _rpr_xml(bold=False, italic=False, underline=False, strike=False, size_pt=11, font="Georgia", color=None, shading=None):
            half_pt = int(round(size_pt * 2))
            parts = [
                f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}"/>',
                f'<w:sz w:val="{half_pt}"/>',
                f'<w:szCs w:val="{half_pt}"/>',
            ]
            if bold:
                parts.append("<w:b/>")
            if italic:
                parts.append("<w:i/>")
            if underline:
                parts.append('<w:u w:val="single"/>')
            if strike:
                parts.append("<w:strike/>")
            if color:
                parts.append(f'<w:color w:val="{html.escape(color)}"/>')
            if shading:
                parts.append(f'<w:shd w:val="clear" w:fill="{html.escape(shading)}"/>')
            return f"<w:rPr>{''.join(parts)}</w:rPr>"

        def _run_xml(txt: str, **r_kwargs) -> str:
            return f'<w:r>{_rpr_xml(**r_kwargs)}<w:t xml:space="preserve">{html.escape(_xml_safe_text(txt))}</w:t></w:r>'

        def _build_ooxml_code_block(code_text: str, raw_lang: str = "") -> str:
            """Builds a 1x1 OOXML shaded syntax-highlighted 10 pt monospace code box with <w:cantSplit/>."""
            norm_lang = normalize_language(raw_lang)
            badge = format_language_badge(raw_lang)
            cell_paras: List[str] = []
            if badge:
                cell_paras.append(
                    '<w:p><w:pPr><w:spacing w:before="0" w:after="60"/></w:pPr>'
                    + _run_xml(badge, bold=True, size_pt=7.5, font="Consolas", color="0284C7")
                    + "</w:p>"
                )

            run_chunks: List[str] = []
            code_toks = [("plain", code_text)] if len(code_text) > 32768 else tokenize_code(code_text, norm_lang)
            code_sz_val = str(int(round(CODE_BLOCK_FONT_SIZE_PT * 2)))
            for tok_type, tok_text in code_toks:
                hex_rgb, is_bold, is_italic = LIGHT_PALETTE.get(tok_type, LIGHT_PALETTE["plain"])
                rpr_bits = [
                    '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas" w:eastAsia="Consolas"/>',
                    f'<w:color w:val="{hex_rgb}"/>',
                    f'<w:sz w:val="{code_sz_val}"/>',
                    f'<w:szCs w:val="{code_sz_val}"/>',
                ]
                if is_bold:
                    rpr_bits.append("<w:b/>")
                if is_italic:
                    rpr_bits.append("<w:i/>")
                rpr_xml = f"<w:rPr>{''.join(rpr_bits)}</w:rPr>"
                esc_tok = html.escape(_xml_safe_text(tok_text), quote=False)
                if "\n" in esc_tok:
                    inner_xml = (
                        '<w:t xml:space="preserve">'
                        + '</w:t><w:br/><w:t xml:space="preserve">'.join(esc_tok.split("\n"))
                        + "</w:t>"
                    )
                elif esc_tok:
                    inner_xml = f'<w:t xml:space="preserve">{esc_tok}</w:t>'
                else:
                    inner_xml = ""
                if inner_xml:
                    run_chunks.append(f"<w:r>{rpr_xml}{inner_xml}</w:r>")

            cell_paras.append(
                '<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="276" w:lineRule="auto"/></w:pPr>'
                + "".join(run_chunks)
                + "</w:p>"
            )

            # 9360 dxa = 6.5 in standard Letter body width (8.5 in minus 1.0 in left/right margins)
            return (
                "<w:tbl>"
                "<w:tblPr>"
                '<w:tblW w:w="9360" w:type="dxa"/>'
                "<w:tblBorders>"
                '<w:top w:val="none"/><w:left w:val="none"/>'
                '<w:bottom w:val="none"/><w:right w:val="none"/>'
                '<w:insideH w:val="none"/><w:insideV w:val="none"/>'
                "</w:tblBorders>"
                "</w:tblPr>"
                "<w:tr><w:trPr><w:cantSplit/></w:trPr>"
                "<w:tc><w:tcPr>"
                '<w:tcW w:w="9360" w:type="dxa"/>'
                '<w:shd w:val="clear" w:fill="F1F5F9"/>'
                "<w:tcBorders>"
                '<w:left w:val="single" w:sz="24" w:space="0" w:color="0284C7"/>'
                '<w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                '<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                "</w:tcBorders>"
                "<w:tcMar>"
                '<w:top w:w="100" w:type="dxa"/><w:bottom w:w="100" w:type="dxa"/>'
                '<w:left w:w="160" w:type="dxa"/><w:right w:w="140" w:type="dxa"/>'
                "</w:tcMar>"
                "</w:tcPr>"
                + "".join(cell_paras)
                + "</w:tc></w:tr></w:tbl>"
            )

        def _ins_xml(txt: str, rev_author: Optional[str] = None, rev_date: Optional[str] = None, **r_kwargs) -> str:
            rid = _next_rev_id()
            ra = html.escape(_xml_safe_text(rev_author or author or "Author"), quote=True)
            rd = html.escape(_xml_safe_text(rev_date or now_iso), quote=True)
            return f'<w:ins w:id="{rid}" w:author="{ra}" w:date="{rd}">{_run_xml(txt, **r_kwargs)}</w:ins>'

        def _del_xml(txt: str, rev_author: Optional[str] = None, rev_date: Optional[str] = None, **r_kwargs) -> str:
            rid = _next_rev_id()
            ra = html.escape(_xml_safe_text(rev_author or author or "Author"), quote=True)
            rd = html.escape(_xml_safe_text(rev_date or now_iso), quote=True)
            return (
                f'<w:del w:id="{rid}" w:author="{ra}" w:date="{rd}">'
                f'<w:r>{_rpr_xml(**r_kwargs)}<w:delText xml:space="preserve">{html.escape(_xml_safe_text(txt))}</w:delText></w:r>'
                '</w:del>'
            )

        def _comment_ref_run(cid: int) -> str:
            return (
                '<w:r><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr>'
                f'<w:commentReference w:id="{cid}"/></w:r>'
            )

        def _footnote_ref_run(fid: int) -> str:
            referenced_fn_ids.add(fid)
            return (
                '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/><w:vertAlign w:val="superscript"/></w:rPr>'
                f'<w:footnoteReference w:id="{fid}"/></w:r>'
            )

        bookmark_counter = [1]
        seen_bookmarks: set = set()
        ext_url_to_rid: Dict[str, str] = {}
        hyperlink_rels: List[Tuple[str, str, str, bool]] = []
        hyperlink_rid_counter = [0]

        def _register_ext_hyperlink(target_url: str) -> str:
            if target_url in ext_url_to_rid:
                return ext_url_to_rid[target_url]
            hyperlink_rid_counter[0] += 1
            rid = f"rIdH{hyperlink_rid_counter[0]}"
            ext_url_to_rid[target_url] = rid
            hyperlink_rels.append((rid, _HYPERLINK_REL_TYPE, target_url, True))
            return rid

        def _hyperlink_label_runs_xml(
            label_text: str,
            *,
            base_bold: bool = False,
            base_italic: bool = False,
            size_pt: float = 11,
            font: str = "Georgia",
        ) -> str:
            chunks: List[str] = []
            for sub_tok in _LINK_LABEL_INLINE_RE.split(label_text or ""):
                if not sub_tok:
                    continue
                if sub_tok.startswith("`") and sub_tok.endswith("`") and len(sub_tok) > 2:
                    chunks.append(
                        _run_xml(
                            sub_tok[1:-1],
                            bold=base_bold,
                            italic=base_italic,
                            underline=True,
                            size_pt=CODE_BLOCK_FONT_SIZE_PT,
                            font="Consolas",
                            color=_HYPERLINK_COLOR_HEX,
                            shading="F1F5F9",
                        )
                    )
                elif sub_tok.startswith("***") and sub_tok.endswith("***") and len(sub_tok) > 6:
                    chunks.append(
                        _run_xml(
                            sub_tok[3:-3],
                            bold=True,
                            italic=True,
                            underline=True,
                            size_pt=size_pt,
                            font=font,
                            color=_HYPERLINK_COLOR_HEX,
                        )
                    )
                elif sub_tok.startswith("**") and sub_tok.endswith("**") and len(sub_tok) > 4:
                    chunks.append(
                        _run_xml(
                            sub_tok[2:-2],
                            bold=True,
                            italic=base_italic,
                            underline=True,
                            size_pt=size_pt,
                            font=font,
                            color=_HYPERLINK_COLOR_HEX,
                        )
                    )
                elif sub_tok.startswith("*") and sub_tok.endswith("*") and len(sub_tok) > 2:
                    chunks.append(
                        _run_xml(
                            sub_tok[1:-1],
                            bold=base_bold,
                            italic=True,
                            underline=True,
                            size_pt=size_pt,
                            font=font,
                            color=_HYPERLINK_COLOR_HEX,
                        )
                    )
                elif sub_tok.startswith("~~") and sub_tok.endswith("~~") and len(sub_tok) > 4:
                    chunks.append(
                        _run_xml(
                            sub_tok[2:-2],
                            bold=base_bold,
                            italic=base_italic,
                            underline=True,
                            strike=True,
                            size_pt=size_pt,
                            font=font,
                            color=_HYPERLINK_COLOR_HEX,
                        )
                    )
                else:
                    chunks.append(
                        _run_xml(
                            sub_tok,
                            bold=base_bold,
                            italic=base_italic,
                            underline=True,
                            size_pt=size_pt,
                            font=font,
                            color=_HYPERLINK_COLOR_HEX,
                        )
                    )
            return "".join(chunks)

        def _pure_link_or_plain_xml(
            label_text: str,
            raw_target: str,
            *,
            base_bold: bool = False,
            base_italic: bool = False,
            size_pt: float = 11,
            font: str = "Georgia",
            plain_cb=None,
        ) -> str:
            kind, norm_target = _classify_markdown_link_target(raw_target)
            if kind == "external":
                rid = _register_ext_hyperlink(norm_target)
                inner_runs = _hyperlink_label_runs_xml(
                    label_text, base_bold=base_bold, base_italic=base_italic, size_pt=size_pt, font=font
                )
                return f'<w:hyperlink r:id="{rid}" w:history="1">{inner_runs}</w:hyperlink>'
            if kind == "internal":
                bm_target = _sanitize_docx_bookmark(norm_target)
                inner_runs = _hyperlink_label_runs_xml(
                    label_text, base_bold=base_bold, base_italic=base_italic, size_pt=size_pt, font=font
                )
                return f'<w:hyperlink w:anchor="{html.escape(bm_target, quote=True)}" w:history="1">{inner_runs}</w:hyperlink>'
            if plain_cb is not None:
                plain_cb(label_text)
                return ""
            return _run_xml(label_text, bold=base_bold, italic=base_italic, size_pt=size_pt, font=font)

        def _build_inline_xml(text: str, base_bold=False, base_italic=False, size_pt=11, font="Georgia") -> str:
            # First inject any explicit anchored track changes via sentinel placeholders (%%MW_TC_N%%)
            # so subsequent inline Markdown tokenization does not split or escape raw revision XML.
            work = text
            tc_placeholders: Dict[str, str] = {}
            anchored_comments_in_line: List[Tuple[str, int]] = []
            for idx_tc, tc in enumerate(pending_revisions):
                if not tc["placed"] and tc["anchor"] and tc["anchor"] in work:
                    tc["placed"] = True
                    placeholder = f"%%MW_TC_{idx_tc}%%"
                    if tc["type"] == "del":
                        tc_xml = _del_xml(
                            tc["text"] or tc["anchor"],
                            rev_author=tc["author"],
                            rev_date=tc["date"],
                            bold=base_bold,
                            italic=base_italic,
                            size_pt=size_pt,
                            font=font,
                        )
                        work = work.replace(tc["anchor"], placeholder, 1)
                    elif tc["type"] == "replace":
                        tc_xml = (
                            _del_xml(
                                tc["old"] or tc["anchor"],
                                rev_author=tc["author"],
                                rev_date=tc["date"],
                                bold=base_bold,
                                italic=base_italic,
                                size_pt=size_pt,
                                font=font,
                            )
                            + _ins_xml(
                                tc["new"] or tc["text"],
                                rev_author=tc["author"],
                                rev_date=tc["date"],
                                bold=base_bold,
                                italic=base_italic,
                                size_pt=size_pt,
                                font=font,
                            )
                        )
                        work = work.replace(tc["anchor"], placeholder, 1)
                    else:
                        tc_xml = _ins_xml(
                            tc["text"] or tc["new"],
                            rev_author=tc["author"],
                            rev_date=tc["date"],
                            bold=base_bold,
                            italic=base_italic,
                            size_pt=size_pt,
                            font=font,
                        )
                        work = work.replace(tc["anchor"], f"{tc['anchor']}{placeholder}", 1)
                    tc_placeholders[placeholder] = tc_xml

            for c_entry in pending_explicit_comments:
                if not c_entry["placed"] and c_entry["anchor"] and c_entry["anchor"] in work:
                    c_entry["placed"] = True
                    anchored_comments_in_line.append((c_entry["anchor"], c_entry["id"]))

            xml_runs: List[str] = []

            # Split plain segments recursively around anchored comment substrings so each
            # commentRangeStart/End pair wraps visible runs cleanly without breaking sibling tags.
            def _emit_plain_with_anchors(segment: str) -> None:
                if not segment:
                    return
                for anc_txt, cid in list(anchored_comments_in_line):
                    if anc_txt in segment:
                        before, after = segment.split(anc_txt, 1)
                        anchored_comments_in_line.remove((anc_txt, cid))
                        if before:
                            _emit_plain_with_anchors(before)
                        xml_runs.append(f'<w:commentRangeStart w:id="{cid}"/>')
                        xml_runs.append(_run_xml(anc_txt, bold=base_bold, italic=base_italic, size_pt=size_pt, font=font))
                        xml_runs.append(f'<w:commentRangeEnd w:id="{cid}"/>')
                        xml_runs.append(_comment_ref_run(cid))
                        if after:
                            _emit_plain_with_anchors(after)
                        return
                xml_runs.append(_run_xml(segment, bold=base_bold, italic=base_italic, size_pt=size_pt, font=font))

            for tok in _tokenize_docx_inline_linear(work, include_footnotes=True):
                if not tok:
                    continue
                inline_math_inner = _extract_inline_math_inner(tok)
                if tok in tc_placeholders:
                    xml_runs.append(tc_placeholders[tok])
                elif tok.startswith("{++") and tok.endswith("++}"):
                    xml_runs.append(_ins_xml(tok[3:-3], bold=base_bold, italic=base_italic, size_pt=size_pt, font=font))
                elif tok.startswith("{--") and tok.endswith("--}"):
                    xml_runs.append(_del_xml(tok[3:-3], bold=base_bold, italic=base_italic, size_pt=size_pt, font=font))
                elif tok.startswith("{~~") and tok.endswith("~~}") and "~>" in tok:
                    old_s, new_s = tok[3:-3].split("~>", 1)
                    xml_runs.append(_del_xml(old_s, bold=base_bold, italic=base_italic, size_pt=size_pt, font=font))
                    xml_runs.append(_ins_xml(new_s, bold=base_bold, italic=base_italic, size_pt=size_pt, font=font))
                elif tok.startswith("{>>") and tok.endswith("<<}"):
                    c_auth, c_txt = _parse_critic_comment(tok[3:-3], default_author=author or "Reviewer")
                    cid = _register_comment(c_txt, c_author=c_auth)
                    comments_registry[cid]["placed"] = True
                    if xml_runs:
                        prev_run = xml_runs.pop()
                        xml_runs.append(f'<w:commentRangeStart w:id="{cid}"/>')
                        xml_runs.append(prev_run)
                        xml_runs.append(f'<w:commentRangeEnd w:id="{cid}"/>')
                        xml_runs.append(_comment_ref_run(cid))
                    else:
                        xml_runs.append(f'<w:commentRangeStart w:id="{cid}"/>')
                        xml_runs.append(f'<w:commentRangeEnd w:id="{cid}"/>')
                        xml_runs.append(_comment_ref_run(cid))
                elif tok.startswith("[^comment:") and tok.endswith("]"):
                    c_txt = tok[len("[^comment:"):-1].strip()
                    cid = _register_comment(c_txt)
                    comments_registry[cid]["placed"] = True
                    # Wrap previous run if one exists so commentRange covers visible text
                    if xml_runs:
                        prev_run = xml_runs.pop()
                        xml_runs.append(f'<w:commentRangeStart w:id="{cid}"/>')
                        xml_runs.append(prev_run)
                        xml_runs.append(f'<w:commentRangeEnd w:id="{cid}"/>')
                        xml_runs.append(_comment_ref_run(cid))
                    else:
                        xml_runs.append(f'<w:commentRangeStart w:id="{cid}"/>')
                        xml_runs.append(f'<w:commentRangeEnd w:id="{cid}"/>')
                        xml_runs.append(_comment_ref_run(cid))
                elif tok.startswith("[^") and tok.endswith("]"):
                    fn_lbl = tok[2:-1].strip()
                    if fn_lbl in fn_label_to_id:
                        xml_runs.append(_footnote_ref_run(fn_label_to_id[fn_lbl]))
                    else:
                        _emit_plain_with_anchors(tok)
                elif tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
                    xml_runs.append(
                        _run_xml(
                            tok[1:-1],
                            size_pt=CODE_BLOCK_FONT_SIZE_PT,
                            font="Consolas",
                            color="1E293B",
                            shading="F1F5F9",
                        )
                    )
                elif inline_math_inner is not None and (latex_inline_to_omml is not None or latex_to_omml_xml is not None):
                    om_xml = ""
                    try:
                        if latex_inline_to_omml is not None:
                            om_el = latex_inline_to_omml(inline_math_inner)
                            if om_el is not None:
                                om_xml = _serialize_omml_elem(om_el)
                        elif latex_to_omml_xml is not None:
                            om_xml = latex_to_omml_xml(inline_math_inner, display=False)
                    except Exception as exc:
                        log_suppressed(_logger, f"Pure XML inline OMML conversion failed for {inline_math_inner!r}", exc)
                    if om_xml:
                        xml_runs.append(om_xml)
                    else:
                        _emit_plain_with_anchors(tok)
                elif tok.startswith("[") and "](" in tok and tok.endswith(")"):
                    parsed_lnk = _parse_md_link_token(tok)
                    if parsed_lnk is not None:
                        hl_xml = _pure_link_or_plain_xml(
                            parsed_lnk[0],
                            parsed_lnk[1],
                            base_bold=base_bold,
                            base_italic=base_italic,
                            size_pt=size_pt,
                            font=font,
                            plain_cb=_emit_plain_with_anchors,
                        )
                        if hl_xml:
                            xml_runs.append(hl_xml)
                    else:
                        _emit_plain_with_anchors(tok)
                elif tok.startswith("<") and tok.endswith(">") and ":" in tok:
                    inner_u = tok[1:-1].strip()
                    kind, norm_u = _classify_markdown_link_target(inner_u)
                    if kind == "external":
                        disp_lbl = norm_u[7:] if norm_u.lower().startswith("mailto:") else norm_u
                        hl_xml = _pure_link_or_plain_xml(
                            disp_lbl,
                            norm_u,
                            base_bold=base_bold,
                            base_italic=base_italic,
                            size_pt=size_pt,
                            font=font,
                            plain_cb=_emit_plain_with_anchors,
                        )
                        if hl_xml:
                            xml_runs.append(hl_xml)
                    else:
                        _emit_plain_with_anchors(inner_u)
                elif tok.lower().startswith(("http://", "https://")):
                    url_core, trail_punct = _split_bare_url_trailing_punct(tok)
                    hl_xml = _pure_link_or_plain_xml(
                        url_core,
                        url_core,
                        base_bold=base_bold,
                        base_italic=base_italic,
                        size_pt=size_pt,
                        font=font,
                        plain_cb=_emit_plain_with_anchors,
                    )
                    if hl_xml:
                        xml_runs.append(hl_xml)
                    if trail_punct:
                        _emit_plain_with_anchors(trail_punct)
                elif tok.startswith("***") and tok.endswith("***") and len(tok) > 6:
                    xml_runs.append(_run_xml(tok[3:-3], bold=True, italic=True, size_pt=size_pt, font=font))
                elif tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
                    xml_runs.append(_run_xml(tok[2:-2], bold=True, italic=base_italic, size_pt=size_pt, font=font))
                elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
                    xml_runs.append(_run_xml(tok[1:-1], bold=base_bold, italic=True, size_pt=size_pt, font=font))
                elif tok.startswith("__") and tok.endswith("__") and len(tok) > 4:
                    xml_runs.append(_run_xml(tok[2:-2], bold=base_bold, italic=base_italic, underline=True, size_pt=size_pt, font=font))
                elif tok.startswith("~~") and tok.endswith("~~") and len(tok) > 4:
                    xml_runs.append(_run_xml(tok[2:-2], bold=base_bold, italic=base_italic, strike=True, size_pt=size_pt, font=font))
                else:
                    _emit_plain_with_anchors(tok)

            return "".join(xml_runs)

        sections_data: List[Dict[str, Any]] = []
        current_orientation = "portrait"
        current_pg_fmt: Optional[str] = None
        current_pg_start: Optional[int] = None
        current_title_pg = False
        has_pure_md_content = False
        body_elements: List[str] = []

        def add_p(text: str, style: Optional[str] = None, align: Optional[str] = None,
                  bold: bool = False, italic: bool = False, size_pt: int = 11,
                  font: str = "Georgia", raw_runs: Optional[str] = None,
                  keep_next: bool = False, widow_control: bool = False,
                  bookmark_name: Optional[str] = None):
            p_pr = []
            if style:
                p_pr.append(f'<w:pStyle w:val="{html.escape(style)}"/>')
            if keep_next:
                p_pr.append("<w:keepNext/>")
            if widow_control:
                p_pr.append("<w:widowControl/>")
            if align:
                p_pr.append(f'<w:jc w:val="{align}"/>')
            p_pr_xml = f"<w:pPr>{''.join(p_pr)}</w:pPr>" if p_pr else ""
            inner = raw_runs if raw_runs is not None else _build_inline_xml(
                text, base_bold=bold, base_italic=italic, size_pt=size_pt, font=font
            )
            if bookmark_name:
                bm_id = bookmark_counter[0]
                bookmark_counter[0] += 1
                esc_bm = html.escape(bookmark_name, quote=True)
                body_elements.append(
                    f'<w:p>{p_pr_xml}<w:bookmarkStart w:id="{bm_id}" w:name="{esc_bm}"/>'
                    f'{inner}<w:bookmarkEnd w:id="{bm_id}"/></w:p>'
                )
            else:
                body_elements.append(f"<w:p>{p_pr_xml}{inner}</w:p>")

        def _commit_pure_section() -> None:
            nonlocal body_elements, has_pure_md_content
            sections_data.append({
                "orientation": current_orientation,
                "elements": body_elements,
                "page_num_fmt": current_pg_fmt,
                "page_num_start": current_pg_start,
                "title_pg": current_title_pg,
            })
            body_elements = []
            has_pure_md_content = False

        def _switch_pure_section(target_orient: str) -> None:
            nonlocal current_orientation, current_pg_start, current_title_pg
            norm_orient = "landscape" if str(target_orient).strip().lower() == "landscape" else "portrait"
            if norm_orient == current_orientation:
                return
            _commit_pure_section()
            current_orientation = norm_orient
            current_pg_start = None
            current_title_pg = False

        def _apply_pure_pagenum(fmt: str, start: Optional[int]) -> None:
            nonlocal current_pg_fmt, current_pg_start, current_title_pg
            if has_pure_md_content or current_title_pg:
                _commit_pure_section()
                current_title_pg = False
            current_pg_fmt = fmt
            current_pg_start = start

        def _apply_pure_titlepage_unnumbered() -> None:
            nonlocal current_title_pg
            if has_pure_md_content:
                _commit_pure_section()
            current_title_pg = True

        # Title & Author use Title/Subtitle styles for clean OpenXML body-font consistency
        add_p(title, style="Title", align="center", bold=True, size_pt=24)
        add_p(author, style="Subtitle", align="center", italic=True, size_pt=13)
        add_p("", raw_runs="")

        # Media & drawing registry for local Markdown images & Mermaid diagrams (native <asvg:svgBlip>)
        media_binary_parts: Dict[str, bytes] = {}
        media_rels: List[Tuple[str, str, str]] = []
        media_ct_defaults: Dict[str, str] = {}
        media_rid_counter = [1000]
        media_raster_idx = [0]
        media_svg_idx = [0]
        drawing_id_counter = [1]
        mermaid_counter = [0]

        def _alloc_media_rid() -> str:
            media_rid_counter[0] += 1
            return f"rIdM{media_rid_counter[0]}"

        def _embed_pure_image_files(
            raster_path: str,
            svg_path: Optional[str],
            alt_text: str,
        ) -> bool:
            if not raster_path or not os.path.isfile(raster_path):
                return False
            with open(raster_path, "rb") as fh_r:
                raster_bytes = fh_r.read()
            if not raster_bytes:
                return False

            r_ext = os.path.splitext(raster_path)[1].lower().lstrip(".") or "png"
            if r_ext == "jpg":
                r_ext = "jpeg"
            mime_map = {
                "png": "image/png",
                "jpeg": "image/jpeg",
                "gif": "image/gif",
                "bmp": "image/bmp",
                "webp": "image/webp",
            }
            media_ct_defaults[r_ext] = mime_map.get(r_ext, "image/png")

            media_raster_idx[0] += 1
            raster_member = f"word/media/image{media_raster_idx[0]}.{r_ext}"
            media_binary_parts[raster_member] = raster_bytes
            raster_rid = _alloc_media_rid()
            media_rels.append((
                raster_rid,
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                f"media/image{media_raster_idx[0]}.{r_ext}",
            ))

            ext_lst_xml = ""
            if svg_path and os.path.isfile(svg_path):
                from multiwriter.docx_engine.svg_vector import (
                    ASVG_NS,
                    A_NS,
                    R_NS,
                    SVG_CONTENT_TYPE,
                    SVG_EXT_URI,
                )

                with open(svg_path, "rb") as fh_s:
                    svg_bytes = fh_s.read()
                if svg_bytes:
                    media_svg_idx[0] += 1
                    svg_member = f"word/media/image_vec_{media_svg_idx[0]}.svg"
                    media_binary_parts[svg_member] = svg_bytes
                    svg_rid = _alloc_media_rid()
                    media_rels.append((
                        svg_rid,
                        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                        f"media/image_vec_{media_svg_idx[0]}.svg",
                    ))
                    media_ct_defaults["svg"] = SVG_CONTENT_TYPE
                    ext_lst_xml = (
                        f'<a:extLst xmlns:a="{A_NS}">'
                        f'<a:ext uri="{SVG_EXT_URI}">'
                        f'<asvg:svgBlip xmlns:asvg="{ASVG_NS}" xmlns:r="{R_NS}" r:embed="{svg_rid}"/>'
                        f"</a:ext></a:extLst>"
                    )

            max_w = 8.5 if current_orientation == "landscape" else 6.0
            max_h = 5.5 if current_orientation == "landscape" else 7.5
            fit_w_in, fit_h_in = _fit_docx_image_dimensions_in(raster_path, max_w_in=max_w, max_h_in=max_h)
            cx = max(91440, int(round(fit_w_in * 914400)))
            cy = max(91440, int(round(fit_h_in * 914400)))
            did = drawing_id_counter[0]
            drawing_id_counter[0] += 1
            pic_name = html.escape(os.path.basename(svg_path or raster_path))
            drawing_xml = (
                "<w:r><w:drawing>"
                '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
                'distT="0" distB="0" distL="0" distR="0">'
                f'<wp:extent cx="{cx}" cy="{cy}"/>'
                f'<wp:docPr id="{did}" name="{pic_name}"/>'
                '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                f'<pic:nvPicPr><pic:cNvPr id="{did}" name="{pic_name}"/><pic:cNvPicPr/></pic:nvPicPr>'
                f'<pic:blipFill><a:blip r:embed="{raster_rid}">{ext_lst_xml}</a:blip>'
                '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
                "</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
            )
            add_p(
                "",
                style="Caption",
                align="center",
                raw_runs=drawing_xml,
                keep_next=bool(alt_text),
                widow_control=True,
            )
            if alt_text:
                add_p(alt_text, style="Caption", align="center", italic=True, size_pt=10, widow_control=True)
            return True

        def _embed_pure_markdown_image(raw_target: str, alt_text: str) -> bool:
            primary_path, svg_path = cls._resolve_local_image_asset(
                raw_target, output_path, base_dir=base_dir
            )
            if not primary_path:
                return False
            tmp_ctx: Optional[tempfile.TemporaryDirectory] = None
            try:
                if svg_path:
                    from multiwriter.docx_engine.svg_vector import rasterize_svg_to_png

                    if primary_path.lower().endswith(".png"):
                        raster_path = primary_path
                    else:
                        tmp_ctx = tempfile.TemporaryDirectory(prefix="multiwriter_pure_svg_")
                        raster_path = os.path.join(tmp_ctx.name, "fallback.png")
                        if not rasterize_svg_to_png(svg_path, raster_path, dpi=600):
                            return False
                else:
                    raster_path = primary_path

                return _embed_pure_image_files(raster_path, svg_path, alt_text)
            except Exception as exc:
                log_suppressed(_logger, f"Pure OOXML image embedding failed for {raw_target!r}", exc)
                return False
            finally:
                if tmp_ctx is not None:
                    try:
                        tmp_ctx.cleanup()
                    except OSError as exc:
                        log_suppressed(_logger, "Failed cleaning up temporary pure OOXML SVG directory", exc)

        mermaid_tmp_ctx = tempfile.TemporaryDirectory(prefix="multiwriter_pure_mermaid_")

        def _embed_pure_mermaid_block(mermaid_src: str, explicit_cap: Optional[str]) -> None:
            mermaid_counter[0] += 1
            fig_idx = mermaid_counter[0]
            svg_p, png_p = cls._render_mermaid_to_svg_and_png(
                mermaid_src, mermaid_tmp_ctx.name, fig_idx, theme="light"
            )
            if svg_p and png_p:
                caption_text = cls._extract_mermaid_caption(mermaid_src, fig_idx, explicit_cap)
                if _embed_pure_image_files(png_p, svg_p, caption_text):
                    return
            body_elements.append(_build_ooxml_code_block(mermaid_src, "mermaid"))

        # Parse Markdown body
        lines = cleaned_body.split("\n")
        in_table = False
        table_rows: List[str] = []
        in_code = False
        code_buf: List[str] = []
        code_lang = ""
        in_math = False
        math_buf: List[str] = []
        math_closer = "$$"
        in_math_env = False
        math_env_name = ""
        math_env_depth = 0
        eq_counter = [0]
        pending_caption: Optional[str] = None

        def _emit_pure_display_math(math_body: str) -> None:
            cleaned_m = (math_body or "").strip()
            if not cleaned_m:
                return
            plan_items: List[Dict[str, Any]] = []
            if build_display_equation_omml_plan is not None:
                try:
                    plan_items = build_display_equation_omml_plan(cleaned_m, eq_counter=eq_counter)
                except Exception as exc:
                    log_suppressed(_logger, f"Pure XML display OMML plan failed for {cleaned_m[:60]!r}", exc)
                    plan_items = []
            elif latex_equation_to_omml_paras is not None:
                try:
                    omml_paras = latex_equation_to_omml_paras(cleaned_m)
                    plan_items = [
                        {"omml_para": omp, "line_labels": [], "has_numbers": False, "per_line": False}
                        for omp in (omml_paras or [])
                    ]
                except Exception as exc:
                    log_suppressed(_logger, f"Pure XML display OMML conversion failed for {cleaned_m[:60]!r}", exc)
                    plan_items = []

            if plan_items:
                avail_dxa = 12960 if current_orientation == "landscape" else 9360
                num_dxa = 1296
                eq_dxa = max(3600, avail_dxa - num_dxa)
                for item in plan_items:
                    om_xml = _serialize_omml_elem(item["omml_para"])
                    line_labels = list(item.get("line_labels") or [])
                    if item.get("has_numbers") and line_labels:
                        num_paras_xml: List[str] = []
                        for lbl_txt in line_labels:
                            inner_num = (
                                _run_xml(lbl_txt, size_pt=11, font="Georgia", color="475569")
                                if lbl_txt
                                else ""
                            )
                            num_paras_xml.append(
                                '<w:p><w:pPr><w:widowControl/><w:keepTogether/>'
                                '<w:spacing w:before="20" w:after="20"/>'
                                f'<w:jc w:val="right"/></w:pPr>{inner_num}</w:p>'
                            )
                        body_elements.append(
                            "<w:tbl>"
                            "<w:tblPr>"
                            f'<w:tblW w:w="{avail_dxa}" w:type="dxa"/>'
                            '<w:jc w:val="center"/>'
                            "<w:tblBorders>"
                            '<w:top w:val="none"/><w:left w:val="none"/>'
                            '<w:bottom w:val="none"/><w:right w:val="none"/>'
                            '<w:insideH w:val="none"/><w:insideV w:val="none"/>'
                            "</w:tblBorders>"
                            "</w:tblPr>"
                            f'<w:tblGrid><w:gridCol w:w="{eq_dxa}"/><w:gridCol w:w="{num_dxa}"/></w:tblGrid>'
                            "<w:tr><w:trPr><w:cantSplit/></w:trPr>"
                            f'<w:tc><w:tcPr><w:tcW w:w="{eq_dxa}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>'
                            f'<w:p><w:pPr><w:widowControl/><w:keepTogether/><w:jc w:val="center"/></w:pPr>{om_xml}</w:p>'
                            "</w:tc>"
                            f'<w:tc><w:tcPr><w:tcW w:w="{num_dxa}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>'
                            + "".join(num_paras_xml)
                            + "</w:tc></w:tr></w:tbl>"
                        )
                    else:
                        body_elements.append(
                            f'<w:p><w:pPr><w:widowControl/><w:keepTogether/><w:jc w:val="center"/></w:pPr>{om_xml}</w:p>'
                        )
                return
            add_p(cleaned_m, align="center", size_pt=11)

        def _peek_following_pure_caption(start_idx: int) -> Tuple[Optional[str], int]:
            j = start_idx
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines):
                cand = lines[j].strip()
                m_cmt = _MERMAID_CAPTION_COMMENT_RE.match(cand)
                if m_cmt:
                    return m_cmt.group(1).strip(), j + 1
                m_fig = _ITALIC_FIGURE_CAPTION_RE.match(cand)
                if m_fig:
                    return m_fig.group(1).strip(), j + 1
            return None, start_idx

        def _render_pure_table(t_rows: List[str]) -> str:
            return cls._build_ooxml_table(
                t_rows,
                inline_renderer=lambda c_txt, is_hdr: _build_inline_xml(c_txt, base_bold=is_hdr, size_pt=10),
            )

        try:
            line_idx = 0
            while line_idx < len(lines):
                line = lines[line_idx]
                line_idx += 1
                stripped = line.strip()

                if stripped.startswith("```"):
                    if in_code:
                        if stripped.strip("`") != "":
                            code_buf.append(line)
                            continue
                        in_code = False
                        block_src = "\n".join(code_buf)
                        block_lang = code_lang
                        code_buf = []
                        code_lang = ""
                        if block_lang.strip().lower() == "mermaid":
                            cap_to_use = pending_caption
                            pending_caption = None
                            if not cap_to_use:
                                follow_cap, next_idx = _peek_following_pure_caption(line_idx)
                                if follow_cap:
                                    cap_to_use = follow_cap
                                    line_idx = next_idx
                            _embed_pure_mermaid_block(block_src, cap_to_use)
                            has_pure_md_content = True
                        else:
                            pending_caption = None
                            body_elements.append(_build_ooxml_code_block(block_src, block_lang))
                            has_pure_md_content = True
                    else:
                        if in_table:
                            in_table = False
                            body_elements.append(_render_pure_table(table_rows))
                            table_rows = []
                        in_code = True
                        code_buf = []
                        code_lang = stripped[3:].strip()
                    continue

                if in_code:
                    code_buf.append(line)
                    continue

                if in_math_env:
                    math_buf.append(line)
                    open_tok = f"\\begin{{{math_env_name}}}"
                    close_tok = f"\\end{{{math_env_name}}}"
                    math_env_depth += line.count(open_tok) - line.count(close_tok)
                    if math_env_depth <= 0:
                        in_math_env = False
                        _emit_pure_display_math("\n".join(math_buf))
                        math_buf = []
                        math_env_name = ""
                        math_env_depth = 0
                        has_pure_md_content = True
                    continue

                if in_math:
                    if stripped.endswith(math_closer):
                        tail = stripped[: -len(math_closer)].strip()
                        if tail:
                            math_buf.append(tail)
                        in_math = False
                        _emit_pure_display_math("\n".join(math_buf))
                        math_buf = []
                        has_pure_md_content = True
                    else:
                        math_buf.append(line)
                    continue

                if stripped.startswith("$$"):
                    if in_table:
                        in_table = False
                        body_elements.append(_render_pure_table(table_rows))
                        table_rows = []
                    pending_caption = None
                    if len(stripped) > 4 and stripped.endswith("$$"):
                        _emit_pure_display_math(stripped[2:-2])
                        has_pure_md_content = True
                    else:
                        in_math = True
                        math_closer = "$$"
                        first_bit = stripped[2:].strip()
                        math_buf = [first_bit] if first_bit else []
                    continue
                if stripped.startswith(r"\["):
                    if in_table:
                        in_table = False
                        body_elements.append(_render_pure_table(table_rows))
                        table_rows = []
                    pending_caption = None
                    if len(stripped) > 4 and stripped.endswith(r"\]"):
                        _emit_pure_display_math(stripped[2:-2])
                        has_pure_md_content = True
                    else:
                        in_math = True
                        math_closer = r"\]"
                        first_bit = stripped[2:].strip()
                        math_buf = [first_bit] if first_bit else []
                    continue
                m_disp_env = _DISPLAY_MATH_BEGIN_RE.match(stripped)
                if m_disp_env:
                    if in_table:
                        in_table = False
                        body_elements.append(_render_pure_table(table_rows))
                        table_rows = []
                    pending_caption = None
                    env_nm = m_disp_env.group(1)
                    open_tok = f"\\begin{{{env_nm}}}"
                    close_tok = f"\\end{{{env_nm}}}"
                    depth = stripped.count(open_tok) - stripped.count(close_tok)
                    if depth <= 0:
                        _emit_pure_display_math(stripped)
                        has_pure_md_content = True
                    else:
                        in_math_env = True
                        math_env_name = env_nm
                        math_env_depth = depth
                        math_buf = [line]
                    continue

                if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
                    pending_caption = None
                    if not in_table:
                        in_table = True
                        table_rows = []
                    table_rows.append(stripped)
                    continue
                elif in_table:
                    in_table = False
                    body_elements.append(_render_pure_table(table_rows))
                    table_rows = []
                    has_pure_md_content = True

                if not stripped:
                    continue

                sec_m = _SECTION_ORIENT_RE.match(stripped)
                if sec_m:
                    pending_caption = None
                    _switch_pure_section(sec_m.group(1).lower())
                    continue

                tp_m = _SECTION_TITLEPAGE_UNNUMBERED_RE.match(stripped)
                if tp_m:
                    pending_caption = None
                    _apply_pure_titlepage_unnumbered()
                    continue

                pg_m = _SECTION_PAGENUM_RE.match(stripped)
                if pg_m:
                    pending_caption = None
                    pg_fmt = _normalize_pagenum_fmt(pg_m.group(1))
                    pg_start = int(pg_m.group(2)) if pg_m.group(2) else None
                    _apply_pure_pagenum(pg_fmt, pg_start)
                    continue

                cap_m = _MERMAID_CAPTION_COMMENT_RE.match(stripped)
                if cap_m:
                    pending_caption = cap_m.group(1).strip()
                    continue

                img_m = _MD_IMAGE_LINE_RE.match(stripped)
                if img_m:
                    pending_caption = None
                    alt_text = (img_m.group(1) or "").strip()
                    raw_target = (img_m.group(2) or img_m.group(3) or "").strip()
                    if _embed_pure_markdown_image(raw_target, alt_text):
                        has_pure_md_content = True
                        continue

                pending_caption = None
                h_match = _MD_HEADING_LINE_RE.match(stripped)
                if stripped in ("---pagebreak---", "<!-- pagebreak -->", "***pagebreak***"):
                    body_elements.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
                    has_pure_md_content = True
                elif h_match:
                    h_lvl = min(6, max(1, len(h_match.group(1))))
                    vis_h, exp_anc = _extract_heading_and_anchor(h_match.group(2))
                    bm_name = _alloc_unique_bookmark(exp_anc if exp_anc else _slugify_heading(vis_h), seen_bookmarks)
                    h_sizes = {1: 20, 2: 16, 3: 13, 4: 12, 5: 11, 6: 11}
                    add_p(
                        vis_h,
                        style=f"Heading{h_lvl}",
                        bold=True,
                        size_pt=h_sizes[h_lvl],
                        keep_next=True,
                        bookmark_name=bm_name,
                    )
                    has_pure_md_content = True
                elif stripped.startswith("> "):
                    add_p(stripped[2:], italic=True, size_pt=11)
                    has_pure_md_content = True
                elif stripped.startswith("- ") or stripped.startswith("* "):
                    add_p("• " + stripped[2:], size_pt=11)
                    has_pure_md_content = True
                elif re.match(r"^\d+\.\s", stripped):
                    add_p(stripped, size_pt=11)
                    has_pure_md_content = True
                else:
                    add_p(stripped, size_pt=11)
                    has_pure_md_content = True

            if in_code and code_buf:
                if code_lang.strip().lower() == "mermaid":
                    _embed_pure_mermaid_block("\n".join(code_buf), pending_caption)
                else:
                    body_elements.append(_build_ooxml_code_block("\n".join(code_buf), code_lang))

            if (in_math or in_math_env) and math_buf:
                _emit_pure_display_math("\n".join(math_buf))

            if in_table and table_rows:
                body_elements.append(_render_pure_table(table_rows))
        finally:
            try:
                mermaid_tmp_ctx.cleanup()
            except OSError as exc:
                log_suppressed(_logger, "Failed cleaning up temporary pure OOXML Mermaid directory", exc)

        # Place any remaining unanchored explicit track_changes as tracked revision paragraphs
        for tc in pending_revisions:
            if tc["placed"]:
                continue
            tc["placed"] = True
            if tc["type"] == "del":
                runs = _del_xml(tc["text"] or tc["old"], rev_author=tc["author"], rev_date=tc["date"])
            elif tc["type"] == "replace":
                runs = (
                    _del_xml(tc["old"], rev_author=tc["author"], rev_date=tc["date"])
                    + _ins_xml(tc["new"] or tc["text"], rev_author=tc["author"], rev_date=tc["date"])
                )
            else:
                runs = _ins_xml(tc["text"] or tc["new"], rev_author=tc["author"], rev_date=tc["date"])
            add_p("", raw_runs=runs)

        # Place any unanchored explicit comments cleanly in Caption-styled paragraph so body font stays pure
        unplaced_comments = [c for c in pending_explicit_comments if not c["placed"]]
        if unplaced_comments:
            c_runs = []
            for c_entry in unplaced_comments:
                c_entry["placed"] = True
                cid = c_entry["id"]
                anchor_lbl = c_entry["anchor"] or title
                c_runs.append(f'<w:commentRangeStart w:id="{cid}"/>')
                c_runs.append(_run_xml(anchor_lbl, italic=True, size_pt=10, color="475569"))
                c_runs.append(f'<w:commentRangeEnd w:id="{cid}"/>')
                c_runs.append(_comment_ref_run(cid))
            add_p("", style="Caption", raw_runs="".join(c_runs))

        # Place any unreferenced explicit footnotes cleanly so footnotes.xml has 0 orphaned entries
        unreferenced_fns = [fid for fid in sorted(fn_id_to_text) if fid not in referenced_fn_ids]
        if unreferenced_fns:
            fn_runs = [_run_xml("Notes:", italic=True, size_pt=10)]
            for fid in unreferenced_fns:
                fn_runs.append(_footnote_ref_run(fid))
            add_p("", raw_runs="".join(fn_runs))

        if bibliography:
            body_elements.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
            add_p("References", style="Heading1", bold=True, size_pt=20)
            for ref_line in bibliography.split("\n"):
                if ref_line.strip():
                    add_p(ref_line.strip(), size_pt=10)

        _commit_pure_section()

        # Relationships & Content Types assembly
        doc_rels: List[Tuple[str, str, str]] = [
            ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles", "styles.xml"),
        ]
        ct_overrides: List[Tuple[str, str]] = [
            ("/word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
            ("/word/styles.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"),
        ]
        extra_parts: Dict[str, str] = {
            "word/styles.xml": cls._build_ooxml_styles_xml(),
        }
        next_rid = 2

        # Comments part
        if comments_registry:
            c_rid = f"rId{next_rid}"
            next_rid += 1
            doc_rels.append((
                c_rid,
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments",
                "comments.xml",
            ))
            ct_overrides.append((
                "/word/comments.xml",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
            ))
            extra_parts["word/comments.xml"] = cls._build_ooxml_comments_xml(comments_registry)

        # Footnotes part
        if fn_id_to_text:
            fn_rid = f"rId{next_rid}"
            next_rid += 1
            doc_rels.append((
                fn_rid,
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes",
                "footnotes.xml",
            ))
            ct_overrides.append((
                "/word/footnotes.xml",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
            ))
            # ISO/IEC 29500 requires separator (-1) and continuationSeparator (0) footnotes before body notes
            fn_nodes = [
                '  <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>',
                '  <w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>',
            ]
            for fid in sorted(fn_id_to_text):
                fn_nodes.append(
                    f'  <w:footnote w:id="{fid}">\n'
                    '    <w:p><w:pPr><w:pStyle w:val="FootnoteText"/></w:pPr>'
                    '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr><w:footnoteRef/></w:r>'
                    f'<w:r><w:t xml:space="preserve"> {html.escape(_xml_safe_text(fn_id_to_text[fid]))}</w:t></w:r></w:p>\n'
                    '  </w:footnote>'
                )
            extra_parts["word/footnotes.xml"] = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">\n'
                + "\n".join(fn_nodes) + "\n"
                "</w:footnotes>"
            )

        margins = cls._normalize_margins_twips(page_margins_in)

        def _build_empty_hf_xml(root_tag: str) -> str:
            return (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<w:{root_tag} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
                '  <w:p/>\n'
                f'</w:{root_tag}>'
            )

        assembled_body: List[str] = []
        final_sect_pr = ""
        n_sections = len(sections_data)

        for sec_idx, sec_rec in enumerate(sections_data, 1):
            sec_orient = sec_rec["orientation"]
            sec_elems = sec_rec["elements"]
            sec_pg_fmt = sec_rec["page_num_fmt"]
            sec_pg_start = sec_rec["page_num_start"]
            sec_title_pg = bool(sec_rec["title_pg"])

            assembled_body.extend(sec_elems)
            sec_hf_refs: List[str] = []

            if header_text or sec_idx > 1 or sec_pg_fmt is not None or sec_title_pg:
                h_rid = f"rId{next_rid}"
                next_rid += 1
                h_fname = f"header{sec_idx}.xml"
                doc_rels.append((
                    h_rid,
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header",
                    h_fname,
                ))
                ct_overrides.append((
                    f"/word/{h_fname}",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
                ))
                extra_parts[f"word/{h_fname}"] = (
                    cls._build_header_footer_xml("hdr", header_text, title, author)
                    if header_text
                    else _build_empty_hf_xml("hdr")
                )
                sec_hf_refs.append(f'<w:headerReference w:type="default" r:id="{h_rid}"/>')

            if sec_title_pg:
                hf1_rid = f"rId{next_rid}"
                next_rid += 1
                hf1_fname = f"header{sec_idx}_first.xml"
                doc_rels.append((
                    hf1_rid,
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header",
                    hf1_fname,
                ))
                ct_overrides.append((
                    f"/word/{hf1_fname}",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
                ))
                extra_parts[f"word/{hf1_fname}"] = _build_empty_hf_xml("hdr")
                sec_hf_refs.append(f'<w:headerReference w:type="first" r:id="{hf1_rid}"/>')

            need_default_footer = bool(footer_text or sec_idx > 1 or sec_pg_fmt is not None or sec_title_pg)
            if need_default_footer:
                ft_rid = f"rId{next_rid}"
                next_rid += 1
                ft_fname = f"footer{sec_idx}.xml"
                doc_rels.append((
                    ft_rid,
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer",
                    ft_fname,
                ))
                ct_overrides.append((
                    f"/word/{ft_fname}",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml",
                ))
                if sec_pg_fmt in ("none", "gobble"):
                    extra_parts[f"word/{ft_fname}"] = _build_empty_hf_xml("ftr")
                elif footer_text:
                    extra_parts[f"word/{ft_fname}"] = cls._build_header_footer_xml("ftr", footer_text, title, author)
                elif sec_pg_fmt is not None:
                    extra_parts[f"word/{ft_fname}"] = cls._build_header_footer_xml("ftr", "{PAGE}", title, author)
                else:
                    extra_parts[f"word/{ft_fname}"] = _build_empty_hf_xml("ftr")
                sec_hf_refs.append(f'<w:footerReference w:type="default" r:id="{ft_rid}"/>')

            if sec_title_pg:
                ft1_rid = f"rId{next_rid}"
                next_rid += 1
                ft1_fname = f"footer{sec_idx}_first.xml"
                doc_rels.append((
                    ft1_rid,
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer",
                    ft1_fname,
                ))
                ct_overrides.append((
                    f"/word/{ft1_fname}",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml",
                ))
                extra_parts[f"word/{ft1_fname}"] = _build_empty_hf_xml("ftr")
                sec_hf_refs.append(f'<w:footerReference w:type="first" r:id="{ft1_rid}"/>')

            type_xml = '<w:type w:val="nextPage"/>' if sec_idx > 1 else ""
            if sec_orient == "landscape":
                pg_sz_xml = '<w:pgSz w:w="15840" w:h="12240" w:orient="landscape"/>'
            else:
                pg_sz_xml = '<w:pgSz w:w="12240" w:h="15840"/>'

            ooxml_fmt = _PAGENUM_FMT_TO_OOXML.get(sec_pg_fmt) if sec_pg_fmt is not None else None
            pg_num_attrs = []
            if ooxml_fmt is not None:
                pg_num_attrs.append(f'w:fmt="{ooxml_fmt}"')
            if sec_pg_start is not None:
                pg_num_attrs.append(f'w:start="{max(1, int(sec_pg_start))}"')
            pg_num_xml = f'<w:pgNumType {" ".join(pg_num_attrs)}/>' if pg_num_attrs else ""
            title_pg_xml = "<w:titlePg/>" if sec_title_pg else ""

            sect_pr_xml = (
                "<w:sectPr>"
                + "".join(sec_hf_refs)
                + type_xml
                + pg_sz_xml
                + f'<w:pgMar w:top="{margins["top"]}" w:right="{margins["right"]}" '
                + f'w:bottom="{margins["bottom"]}" w:left="{margins["left"]}" '
                + 'w:header="720" w:footer="720" w:gutter="0"/>'
                + pg_num_xml
                + title_pg_xml
                + "</w:sectPr>"
            )

            if sec_idx < n_sections:
                assembled_body.append(f"<w:p><w:pPr>{sect_pr_xml}</w:pPr></w:p>")
            else:
                final_sect_pr = sect_pr_xml

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            "<w:body>\n"
            + "\n".join(assembled_body) + "\n"
            + final_sect_pr + "\n"
            "</w:body>\n</w:document>"
        )

        all_doc_rels: List[Tuple[str, str, str, bool]] = [
            (rid, rtype, target, False) for rid, rtype, target in doc_rels
        ]
        if media_rels:
            all_doc_rels.extend((rid, rtype, target, False) for rid, rtype, target in media_rels)
        if hyperlink_rels:
            all_doc_rels.extend(hyperlink_rels)

        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            '  <Default Extension="xml" ContentType="application/xml"/>\n'
            + "".join(
                f'  <Default Extension="{ext}" ContentType="{ctype}"/>\n'
                for ext, ctype in sorted(media_ct_defaults.items())
            )
            + "".join(
                f'  <Override PartName="{part}" ContentType="{ctype}"/>\n'
                for part, ctype in ct_overrides
            )
            + "</Types>"
        )

        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>\n'
            "</Relationships>"
        )

        rel_lines: List[str] = []
        for rid, rtype, target, is_external in all_doc_rels:
            ext_attr = ' TargetMode="External"' if is_external else ""
            rel_lines.append(
                f'  <Relationship Id="{html.escape(rid, quote=True)}" '
                f'Type="{html.escape(rtype, quote=True)}" '
                f'Target="{html.escape(target, quote=True)}"{ext_attr}/>\n'
            )

        doc_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            + "".join(rel_lines)
            + "</Relationships>"
        )

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", content_types_xml)
            z.writestr("_rels/.rels", rels_xml)
            z.writestr("word/_rels/document.xml.rels", doc_rels_xml)
            z.writestr("word/document.xml", doc_xml)
            for member_path, member_xml in extra_parts.items():
                z.writestr(member_path, member_xml)
            for member_path, member_bytes in media_binary_parts.items():
                z.writestr(member_path, member_bytes)

        # Verify-before-overwrite: check ZIP integrity and XML well-formedness BEFORE replacing target file
        docx_payload = zip_buf.getvalue()
        cls._verify_docx_bytes(docx_payload)
        atomic_write_bytes(output_path, docx_payload)
        return output_path

    @classmethod
    def _build_ooxml_table(cls, rows: List[str], inline_renderer=None) -> str:
        """Converts markdown table lines into native WordprocessingML table preserving inline styling and hyperlinks."""
        tbl_parts = [
            '<w:tbl>',
            '<w:tblPr><w:tblBorders>'
            '<w:top w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            '<w:left w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            '<w:right w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
            '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
            '</w:tblBorders></w:tblPr>'
        ]

        cell_token_re = re.compile(
            r"(`[^`\n]+?`|"
            + _INLINE_DOLLAR_MATH_RE_STR + r"|"
            + _INLINE_PAREN_MATH_RE_STR + r"|"
            r"\*\*\*[^*]+?\*\*\*|\*\*[^*]+?\*\*|\*[^*]+?\*|__[^_]+?__|~~[^~]+?~~)"
        )

        def _cell_runs_xml(text: str, is_header_cell: bool) -> str:
            clean_txt = _xml_safe_text(text)
            if inline_renderer is not None:
                return inline_renderer(clean_txt, is_header_cell)
            parts: List[str] = []
            for tok in cell_token_re.split(clean_txt):
                if not tok:
                    continue
                inline_math_inner = _extract_inline_math_inner(tok)
                if inline_math_inner is not None and latex_inline_to_omml is not None:
                    om_xml = ""
                    try:
                        om_el = latex_inline_to_omml(inline_math_inner)
                        if om_el is not None:
                            om_xml = _serialize_omml_elem(om_el)
                    except Exception as exc:
                        log_suppressed(_logger, f"Table cell inline OMML conversion failed for {inline_math_inner!r}", exc)
                    if om_xml:
                        parts.append(om_xml)
                        continue
                if tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
                    b_tag = "<w:b/>" if is_header_cell else ""
                    parts.append(
                        f'<w:r><w:rPr>{b_tag}<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>'
                        '<w:sz w:val="18"/><w:color w:val="1E293B"/><w:shd w:val="clear" w:fill="F1F5F9"/></w:rPr>'
                        f'<w:t xml:space="preserve">{html.escape(tok[1:-1])}</w:t></w:r>'
                    )
                elif tok.startswith("***") and tok.endswith("***") and len(tok) > 6:
                    parts.append(
                        '<w:r><w:rPr><w:b/><w:i/><w:sz w:val="20"/></w:rPr>'
                        f'<w:t xml:space="preserve">{html.escape(tok[3:-3])}</w:t></w:r>'
                    )
                elif tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
                    parts.append(
                        '<w:r><w:rPr><w:b/><w:sz w:val="20"/></w:rPr>'
                        f'<w:t xml:space="preserve">{html.escape(tok[2:-2])}</w:t></w:r>'
                    )
                elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
                    b_tag = "<w:b/>" if is_header_cell else ""
                    parts.append(
                        f'<w:r><w:rPr>{b_tag}<w:i/><w:sz w:val="20"/></w:rPr>'
                        f'<w:t xml:space="preserve">{html.escape(tok[1:-1])}</w:t></w:r>'
                    )
                elif tok.startswith("__") and tok.endswith("__") and len(tok) > 4:
                    b_tag = "<w:b/>" if is_header_cell else ""
                    parts.append(
                        f'<w:r><w:rPr>{b_tag}<w:u w:val="single"/><w:sz w:val="20"/></w:rPr>'
                        f'<w:t xml:space="preserve">{html.escape(tok[2:-2])}</w:t></w:r>'
                    )
                elif tok.startswith("~~") and tok.endswith("~~") and len(tok) > 4:
                    b_tag = "<w:b/>" if is_header_cell else ""
                    parts.append(
                        f'<w:r><w:rPr>{b_tag}<w:strike/><w:sz w:val="20"/></w:rPr>'
                        f'<w:t xml:space="preserve">{html.escape(tok[2:-2])}</w:t></w:r>'
                    )
                else:
                    b_tag = "<w:b/>" if is_header_cell else ""
                    parts.append(
                        f'<w:r><w:rPr>{b_tag}<w:sz w:val="20"/></w:rPr>'
                        f'<w:t xml:space="preserve">{html.escape(tok)}</w:t></w:r>'
                    )
            return "".join(parts)

        parsed_rows: List[List[str]] = []
        for raw_idx, r in enumerate(rows):
            cells = _split_markdown_pipe_row(r)
            if raw_idx == 1 and cells and all(set(c).issubset({"-", ":", " "}) for c in cells):
                continue
            if cells:
                parsed_rows.append(cells)

        ncols = max((len(r) for r in parsed_rows), default=1)
        col_w = max(600, 9360 // max(1, ncols))
        tbl_parts.append("<w:tblGrid>" + (f'<w:gridCol w:w="{col_w}"/>' * ncols) + "</w:tblGrid>")

        for r_idx, cells in enumerate(parsed_rows):
            is_header = r_idx == 0
            padded = cells + [""] * (ncols - len(cells))
            row_pr = "<w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>" if is_header else "<w:trPr><w:cantSplit/></w:trPr>"
            tbl_parts.append(f"<w:tr>{row_pr}")
            for raw_cell_txt in padded[:ncols]:
                diag_pair, cell_txt = _parse_diag_cell(raw_cell_txt)
                bg_color = '<w:shd w:val="clear" w:fill="F8FAFC"/>' if is_header else ""
                diag_bdr = (
                    '<w:tcBorders><w:tl2br w:val="single" w:sz="4" w:space="0" w:color="64748B"/></w:tcBorders>'
                    if diag_pair is not None
                    else ""
                )
                tbl_parts.append(
                    '<w:tc><w:tcPr>' + bg_color + diag_bdr + '</w:tcPr>'
                    f'<w:p>{_cell_runs_xml(cell_txt, is_header)}</w:p></w:tc>'
                )
            tbl_parts.append('</w:tr>')

        tbl_parts.append('</w:tbl>')
        return "\n".join(tbl_parts)

    @classmethod
    def export_odt(
        cls,
        markdown_text: str,
        output_path: str,
        title: str = "Manuscript",
        author: str = "Author",
        bibliography: Optional[str] = None,
        base_dir: Optional[str] = None,
    ) -> str:
        """Exports Markdown text to a valid OASIS ODF 1.2 `.odt` archive via `OdtExporter.export_odt()`."""
        from .odt_export import OdtExporter

        return OdtExporter.export_odt(
            markdown_text,
            output_path,
            title=title,
            author=author,
            base_dir=base_dir,
            bibliography=bibliography,
        )

    @classmethod
    def _build_odt_table(cls, rows: List[str]) -> str:
        out = ['<table:table table:name="Table1">']
        for r in rows:
            cells = [c.strip() for c in r.split("|")[1:-1]]
            if all(set(c).issubset({"-", ":", " "}) for c in cells):
                continue
            out.append('<table:table-row>')
            for c in cells:
                out.append(f'<table:table-cell><text:p>{html.escape(c)}</text:p></table:table-cell>')
            out.append('</table:table-row>')
        out.append('</table:table>')
        return "\n".join(out)

    @classmethod
    def export_rtf(cls, markdown_text: str, output_path: str, title: str = "Manuscript",
                   author: str = "Author", bibliography: Optional[str] = None) -> str:
        """Enhanced RTF export with running headers, footers, tables, and colors."""
        if output_path.lower().endswith(".docx"):
            rtf_path = output_path[:-5] + ".rtf"
        elif output_path.lower().endswith(".rtf"):
            rtf_path = output_path
        else:
            rtf_path = output_path + ".rtf"

        header_rtf = (
            "{\\rtf1\\ansi\\deff0\n"
            "{\\fonttbl{\\f0\\fnil\\fcharset0 Georgia;}{\\f1\\fnil\\fcharset0 Consolas;}}\n"
            "{\\colortbl ;\\red30\\green58\\blue138;\\red71\\green85\\blue105;}\n"
        )
        content = header_rtf
        esc_title = cls._rtf_escape(title)
        esc_author = cls._rtf_escape(author)

        # Header and Footer
        content += "{\\header \\qr \\fs18 " + esc_title + " \\par}\n"
        content += "{\\footer \\qc \\fs18 Page {\\field{\\*\\fldinst PAGE}} of {\\field{\\*\\fldinst NUMPAGES}} \\par}\n"

        content += f"\\qc \\fs36 \\b {esc_title}\\b0 \\par\n"
        content += f"\\qc \\fs24 \\i {esc_author}\\i0 \\par\\par \\ql\n"

        for line in markdown_text.split("\n"):
            line = line.strip()
            if not line:
                content += "\\par\n"
            elif line.startswith("# "):
                content += f"\\fs32 \\b \\cf1 {cls._rtf_escape(line[2:])}\\cf0\\b0 \\par\n"
            elif line.startswith("## "):
                content += f"\\fs28 \\b \\cf1 {cls._rtf_escape(line[3:])}\\cf0\\b0 \\par\n"
            elif line.startswith("### "):
                content += f"\\fs24 \\b {cls._rtf_escape(line[4:])}\\b0 \\par\n"
            elif line in ("---pagebreak---", "<!-- pagebreak -->", "***pagebreak***"):
                content += "\\page\n"
            else:
                content += f"\\fs22 {cls._rtf_escape(line)}\\par\n"

        if bibliography:
            content += "\\page \\fs28 \\b References\\b0 \\par\n"
            for ref in bibliography.split("\n"):
                if ref.strip():
                    content += f"\\fs20 {cls._rtf_escape(ref)}\\par\n"

        content += "}"
        atomic_write(rtf_path, content)
        return rtf_path

    @classmethod
    def _rtf_escape(cls, text: str) -> str:
        return text.replace('\\', '\\\\').replace('{', '\\{').replace('}', '\\}')

    # -------------------------------------------------------------------------
    # 3. Document Utilities: TOC, Readability, Track Changes, Find/Replace
    # -------------------------------------------------------------------------
    @classmethod
    def generate_toc(cls, markdown_text: str, max_depth: int = 3, dot_leader: bool = True) -> str:
        """
        Generates a hierarchical Table of Contents with dot leaders and estimated page numbers.
        """
        lines = markdown_text.split("\n")
        toc_entries = []
        word_accumulator = 0

        for line in lines:
            s = line.strip()
            words_in_line = len(s.split())
            word_accumulator += words_in_line

            if s.startswith("#") and " " in s:
                prefix = s.split(" ", 1)[0]
                level = len(prefix)
                if 1 <= level <= max_depth:
                    heading_text = s[level:].strip()
                    est_page = max(1, int(word_accumulator / 250) + 1)
                    toc_entries.append((level, heading_text, est_page))

        if not toc_entries:
            return "**Table of Contents**\n\n*(No headings found)*\n"

        out = ["## Table of Contents\n"]
        for level, title, page in toc_entries:
            indent = "  " * (level - 1)
            if dot_leader:
                dots = "." * max(4, 45 - len(indent) - len(title) - len(str(page)))
                out.append(f"{indent}- **{title}** {dots} {page}")
            else:
                out.append(f"{indent}- [{title}](#{title.lower().replace(' ', '-')}) (p. {page})")

        return "\n".join(out) + "\n"

    @classmethod
    def calculate_readability(cls, text: str) -> Dict[str, Any]:
        """
        Computes comprehensive readability metrics:
        - Flesch Reading Ease
        - Flesch-Kincaid Grade Level
        - Gunning Fog Index
        - Reading & speaking time estimates
        - Word, syllable, sentence, and character statistics
        """
        clean_txt = re.sub(r"[#*`|~^<>]", "", text)
        words = re.findall(r"\b[A-Za-z0-9'-]+\b", clean_txt)
        num_words = len(words)
        num_chars_with_spaces = len(text)
        num_chars_without_spaces = len(text.replace(" ", "").replace("\n", "").replace("\t", ""))

        # Sentence counting
        sentences = [s for s in re.split(r"[.!?]+", clean_txt) if s.strip()]
        num_sentences = max(1, len(sentences))

        if num_words == 0:
            return {
                "words": 0, "sentences": 0, "characters": num_chars_with_spaces,
                "characters_no_spaces": num_chars_without_spaces,
                "avg_words_per_sentence": 0.0,
                "flesch_reading_ease": 100.0, "flesch_kincaid_grade": 0.0, "gunning_fog": 0.0,
                "coleman_liau": 0.0, "automated_readability_index": 0.0, "smog_index": 0.0,
                "reading_time_min": 0.0, "speaking_time_min": 0.0, "syllables": 0, "complex_words": 0
            }

        # Syllable counter
        def count_syllables(word: str) -> int:
            w = word.lower()
            w = re.sub(r"[^a-z]", "", w)
            if not w: return 1
            if len(w) <= 3: return 1
            w = re.sub(r"(?:[^laeiouy]|ed|es|e)$", "", w)
            w = re.sub(r"^y", "", w)
            syls = len(re.findall(r"[aeiouy]{1,2}", w))
            return max(1, syls)

        total_syllables = sum(count_syllables(w) for w in words)
        complex_words = sum(1 for w in words if count_syllables(w) >= 3)

        # Flesch Reading Ease: 206.835 - 1.015 * (words/sentence) - 84.6 * (syllables/word)
        asl = num_words / num_sentences
        asw = total_syllables / num_words
        reading_ease = round(206.835 - (1.015 * asl) - (84.6 * asw), 1)
        reading_ease = max(0.0, min(100.0, reading_ease))

        # Flesch-Kincaid Grade Level: 0.39 * (words/sentence) + 11.8 * (syllables/word) - 15.59
        fk_grade = round((0.39 * asl) + (11.8 * asw) - 15.59, 1)
        fk_grade = max(0.0, fk_grade)

        # Gunning Fog Index: 0.4 * ((words/sentence) + 100 * (complex_words / words))
        pct_complex = (complex_words / num_words) * 100.0
        gunning_fog = round(0.4 * (asl + pct_complex), 1)

        # Coleman-Liau Index: 0.0588 * L - 0.296 * S - 15.8 (L = letters/100 words, S = sentences/100 words)
        l_val = (num_chars_without_spaces / num_words) * 100.0
        s_val = (num_sentences / num_words) * 100.0
        coleman_liau = round((0.0588 * l_val) - (0.296 * s_val) - 15.8, 1)
        coleman_liau = max(0.0, coleman_liau)

        # Automated Readability Index (ARI): 4.71 * (chars/words) + 0.5 * (words/sentences) - 21.43
        ari = round(4.71 * (num_chars_without_spaces / num_words) + 0.5 * asl - 21.43, 1)
        ari = max(0.0, ari)

        # SMOG Index: 1.0430 * sqrt(complex_words * (30 / sentences)) + 3.1291
        import math
        smog_val = round(1.0430 * math.sqrt(complex_words * (30.0 / num_sentences)) + 3.1291, 1) if num_sentences >= 3 and complex_words > 0 else fk_grade

        # Reading & speaking time (200 wpm reading, 130 wpm speaking)
        reading_time_min = round(num_words / 200.0, 1)
        speaking_time_min = round(num_words / 130.0, 1)

        return {
            "words": num_words,
            "sentences": num_sentences,
            "characters": num_chars_with_spaces,
            "characters_no_spaces": num_chars_without_spaces,
            "syllables": total_syllables,
            "complex_words": complex_words,
            "avg_words_per_sentence": round(asl, 1),
            "flesch_reading_ease": reading_ease,
            "flesch_kincaid_grade": fk_grade,
            "gunning_fog": gunning_fog,
            "coleman_liau": coleman_liau,
            "automated_readability_index": ari,
            "smog_index": smog_val,
            "reading_time_min": reading_time_min,
            "speaking_time_min": speaking_time_min,
        }

    @classmethod
    def apply_track_changes(cls, text: str, mode: str = "show") -> str:
        """
        Processes Track Changes markup:
        - Insertions: {++inserted text++}
        - Deletions: {--deleted text--}
        - Substitutions: {~~old text~>new text~~}
        - Comments: {>>Author: note<<}, [^comment: reviewer note], or <!-- comment: note -->

        Modes:
        - 'show': Retains markup with formatting tags
        - 'accept_all': Accepts all insertions/substitutions, removes deleted text, strips comments
        - 'reject_all': Removes insertions, restores deleted/original text, strips comments
        """
        if mode == "accept_all":
            res = accept_all_changes(text)
            res = _strip_critic_comments_linear(res)
            res = _strip_comment_notes_linear(res)
            return res
        elif mode == "reject_all":
            res = reject_all_changes(text)
            res = _strip_critic_comments_linear(res)
            res = _strip_comment_notes_linear(res)
            return res
        else:
            return text

    @staticmethod
    def list_tracked_changes(md_text: str) -> List[Dict[str, Any]]:
        return list_tracked_changes(md_text)

    @staticmethod
    def accept_all_changes(md_text: str) -> str:
        return accept_all_changes(md_text)

    @staticmethod
    def reject_all_changes(md_text: str) -> str:
        return reject_all_changes(md_text)

    @staticmethod
    def resolve_change_at(md_text: str, index: int, accept: bool = True) -> str:
        return resolve_change_at(md_text, index, accept=accept)

    @staticmethod
    def render_mail_merge(
        template_md: str,
        records: List[Dict[str, Any]],
        output_dir: str,
        fmt: str = "docx",
        filename_field: Optional[str] = None,
        title: str = "Document",
        author: str = "",
    ) -> List[str]:
        return render_mail_merge(
            template_md,
            records,
            output_dir,
            fmt=fmt,
            filename_field=filename_field,
            title=title,
            author=author,
        )

    @classmethod
    def find_and_replace(cls, text: str, search_str: str, replace_str: str,
                         match_case: bool = False, whole_word: bool = False,
                         is_regex: bool = False) -> Tuple[str, int]:
        """
        Executes Find & Replace across document content.
        Returns (modified_text, occurrence_count).
        """
        if not search_str:
            return text, 0

        pattern = search_str if is_regex else re.escape(search_str)
        if whole_word:
            pattern = rf"\b{pattern}\b"

        flags = 0 if match_case else re.IGNORECASE
        count = len(re.findall(pattern, text, flags=flags))
        if is_regex:
            modified = re.sub(pattern, replace_str, text, flags=flags)
        else:
            modified = re.sub(pattern, lambda _m, _rep=replace_str: _rep, text, flags=flags)
        return modified, count

    @classmethod
    def extract_bookmarks_and_references(cls, text: str) -> Dict[str, List[str]]:
        """
        Extracts document bookmarks (e.g., {#sec-intro}) and references (e.g., [See Intro](#sec-intro)).
        """
        bookmarks = re.findall(r"\{#([a-zA-Z0-9_-]+)\}", text)
        ref_matches = re.findall(r"\[([^\]]+)\]\(#([a-zA-Z0-9_-]+)\)", text)
        references = [f"{lbl} -> #{target}" for lbl, target in ref_matches]
        return {
            "bookmarks": list(set(bookmarks)),
            "references": references,
        }

    @classmethod
    def render_headers_footers(cls, template: str, page_num: int = 1,
                               total_pages: int = 1, title: str = "Manuscript",
                               author: str = "Author") -> str:
        """
        Replaces dynamic tokens in headers and footers:
        {PAGE}, {NUMPAGES}, {TITLE}, {AUTHOR}, {DATE}
        """
        today_str = datetime.date.today().strftime("%B %d, %Y")
        res = template.replace("{PAGE}", str(page_num))
        res = res.replace("{NUMPAGES}", str(total_pages))
        res = res.replace("{TITLE}", title)
        res = res.replace("{AUTHOR}", author)
        res = res.replace("{DATE}", today_str)
        return res

    # -------------------------------------------------------------------------
    # Footnotes & Endnotes Management
    # -------------------------------------------------------------------------
    @classmethod
    def extract_footnotes_and_endnotes(cls, text: str) -> Tuple[str, Dict[str, str], Dict[str, str]]:
        """
        Extracts footnotes ([^1]: note text) and endnotes ([^endnote-1]: note text).
        Returns (cleaned_body_text, footnotes_dict, endnotes_dict).
        """
        footnotes: Dict[str, str] = {}
        endnotes: Dict[str, str] = {}
        src = text or ""
        if "[^" not in src or "]:" not in src:
            return "\n".join(src.splitlines()), footnotes, endnotes

        # Match multiline or single-line note definitions outside fenced code blocks: [^label]: text
        note_def_pattern = re.compile(r"^\[\^([a-zA-Z0-9_\-]+)\]:\s*(.*)$")
        fence_pattern = re.compile(r"^(`{3,}|~{3,})")
        cleaned_lines = []
        in_fence = False
        fence_char = ""
        fence_len = 0
        for line in src.splitlines():
            s = line.strip()
            m_f = fence_pattern.match(s)
            if m_f:
                tok = m_f.group(1)
                if not in_fence:
                    in_fence = True
                    fence_char = tok[0]
                    fence_len = len(tok)
                elif tok[0] == fence_char and len(tok) >= fence_len and s == fence_char * len(tok):
                    in_fence = False
                cleaned_lines.append(line)
                continue
            if in_fence:
                cleaned_lines.append(line)
                continue
            m = note_def_pattern.match(line)
            if m:
                label = m.group(1).strip()
                content = m.group(2).strip()
                if label.lower().startswith("end") or "endnote" in label.lower():
                    endnotes[label] = content
                else:
                    footnotes[label] = content
            else:
                cleaned_lines.append(line)

        cleaned_body = "\n".join(cleaned_lines)
        return cleaned_body, footnotes, endnotes

    # -------------------------------------------------------------------------
    # Mail Merge & Templating Engine (LibreOffice & Word Parity)
    # -------------------------------------------------------------------------
    @classmethod
    def mail_merge(cls, template_text: str, data_records: List[Dict[str, Any]]) -> List[str]:
        """
        Performs mail merge on template_text across multiple records.
        Supports <<Field>>, {{Field}}, and {Field} placeholder tokens.
        Also supports conditional logic: {{#if Field}}...{{/if}}.
        """
        merged_documents: List[str] = []

        for record in data_records:
            doc = template_text

            # 1. Process conditionals: {{#if Field}}content{{/if}} in strictly O(N) time
            if "{{#if" in doc and "{{/if}}" in doc:
                cond_open_re = re.compile(r"\{\{#if\s+([a-zA-Z0-9_]+)\}\}")
                out_c: List[str] = []
                pos_c = 0
                n_c = len(doc)
                while pos_c < n_c:
                    mc = cond_open_re.search(doc, pos_c)
                    if not mc:
                        out_c.append(doc[pos_c:])
                        break
                    end_c = doc.find("{{/if}}", mc.end())
                    if end_c == -1:
                        out_c.append(doc[pos_c:])
                        break
                    out_c.append(doc[pos_c : mc.start()])
                    var = mc.group(1)
                    body_c = doc[mc.end() : end_c]
                    val = record.get(var)
                    if val and str(val).strip() and str(val).lower() not in ("false", "0", "no"):
                        out_c.append(body_c)
                    pos_c = end_c + 7
                doc = "".join(out_c)

            # 2. Single-pass field token substitution (prevents double-substitution when values contain {{OtherKey}})
            if record:
                key_alts = "|".join(re.escape(str(k)) for k in sorted(record.keys(), key=lambda x: len(str(x)), reverse=True))
                token_re = re.compile(
                    rf"<<({key_alts})>>|\{{\{{({key_alts})\}}\}}|\{{({key_alts})\}}"
                )

                def _replace_tok(m: re.Match) -> str:
                    k = m.group(1) or m.group(2) or m.group(3)
                    v = record.get(k)
                    return str(v) if v is not None else ""

                doc = token_re.sub(_replace_tok, doc)

            merged_documents.append(doc)

        return merged_documents

    @classmethod
    def mail_merge_to_files(
        cls,
        template_text: str,
        data_records: List[Dict[str, Any]],
        output_dir: str,
        filename_pattern: str = "merged_{i}.docx",
        format_type: str = "docx"
    ) -> List[str]:
        """
        Executes mail merge and exports each merged document to disk as .docx, .odt, or .md.
        """
        os.makedirs(output_dir, exist_ok=True)
        out_real = os.path.realpath(output_dir)
        merged_texts = cls.mail_merge(template_text, data_records)
        created_files = []
        norm_fmt = (format_type or "docx").strip().lower()
        ext = "odt" if norm_fmt == "odt" else ("md" if norm_fmt in ("md", "markdown") else "docx")

        used_names = set()
        for idx, (m_text, rec) in enumerate(zip(merged_texts, data_records), 1):
            # Sanitize interpolated record values so path separators / traversal cannot escape output_dir
            safe_rec = {
                k: PathSecurity.sanitize_filename(str(v))
                for k, v in rec.items()
            }
            raw_fname = filename_pattern.format(i=idx, **safe_rec)
            fname = PathSecurity.sanitize_filename(raw_fname)
            if not fname or fname == "untitled":
                fname = f"merged_{idx}.{ext}"
            stem_base, ext_part = os.path.splitext(fname)
            suffix_n = 2
            while fname.lower() in used_names:
                fname = PathSecurity.sanitize_filename(f"{stem_base}_{suffix_n}{ext_part or '.' + ext}")
                suffix_n += 1
            used_names.add(fname.lower())
            fpath = PathSecurity.safe_join(out_real, fname)
            if norm_fmt == "odt":
                cls.export_odt(m_text, fpath)
            elif norm_fmt in ("md", "markdown"):
                atomic_write(fpath, m_text)
            else:
                cls.export_docx(m_text, fpath)
            created_files.append(fpath)

        return created_files


# ==============================================================================
# Pure Module-Level Track Changes, Comments & Mail Merge Helpers
# ==============================================================================


def list_tracked_changes(md_text: str) -> List[Dict[str, Any]]:
    """List every CriticMarkup redline (`{++...++}`, `{--...--}`, `{~~old~>new~~}`) outside fenced code blocks."""
    src = md_text or ""
    spans = _iter_critic_changes_linear(src)
    if not spans:
        return []
    code_ranges = _fenced_code_ranges(src)
    changes: List[Dict[str, Any]] = []
    idx = 0
    for start, end, ctype, old_t, new_t in spans:
        if _in_ranges(start, code_ranges):
            continue
        if ctype == "ins":
            summary = new_t
        elif ctype == "del":
            summary = old_t
        else:
            summary = f"{old_t} -> {new_t}"
        line_no = src.count("\n", 0, start) + 1
        ctx_lo = max(0, start - 25)
        ctx_hi = min(len(src), end + 25)
        context = src[ctx_lo:ctx_hi].replace("\n", " ").strip()
        changes.append({
            "index": idx,
            "type": ctype,
            "old_text": old_t,
            "new_text": new_t,
            "text": summary,
            "raw": src[start:end],
            "start": start,
            "end": end,
            "line": line_no,
            "context": context,
        })
        idx += 1
    return changes


def accept_all_changes(md_text: str) -> str:
    """Accept all CriticMarkup insertions (`{++...++}`), deletions (`{--...--}`), and substitutions (`{~~old~>new~~}`)."""
    src = md_text or ""
    spans = _iter_critic_changes_linear(src)
    if not spans:
        return src
    code_ranges = _fenced_code_ranges(src)
    out: List[str] = []
    pos = 0
    for start, end, ctype, _old_t, new_t in spans:
        out.append(src[pos:start])
        if _in_ranges(start, code_ranges):
            out.append(src[start:end])
        elif ctype == "ins":
            out.append(new_t)
        elif ctype == "del":
            pass
        else:
            out.append(new_t)
        pos = end
    out.append(src[pos:])
    return "".join(out)


def reject_all_changes(md_text: str) -> str:
    """Reject all CriticMarkup insertions, restoring deleted and original substituted text."""
    src = md_text or ""
    spans = _iter_critic_changes_linear(src)
    if not spans:
        return src
    code_ranges = _fenced_code_ranges(src)
    out: List[str] = []
    pos = 0
    for start, end, ctype, old_t, _new_t in spans:
        out.append(src[pos:start])
        if _in_ranges(start, code_ranges):
            out.append(src[start:end])
        elif ctype == "ins":
            pass
        elif ctype == "del":
            out.append(old_t)
        else:
            out.append(old_t)
        pos = end
    out.append(src[pos:])
    return "".join(out)


def resolve_change_at(md_text: str, index: int, accept: bool = True) -> str:
    """Resolve ONLY the `index`-th (0-based) CriticMarkup redline in `md_text`."""
    src = md_text or ""
    changes = list_tracked_changes(src)
    if index < 0 or index >= len(changes):
        raise IndexError(f"Tracked change index {index} out of range (found {len(changes)} change(s)).")
    ch = changes[index]
    if accept:
        replacement = ch["new_text"] if ch["type"] in ("ins", "sub") else ""
    else:
        replacement = ch["old_text"] if ch["type"] in ("del", "sub") else ""
    return src[: ch["start"]] + replacement + src[ch["end"] :]


def extract_docx_comments(docx_path: str) -> List[Dict[str, Any]]:
    """Read `word/comments.xml` from `docx_path` returning dicts with `id`, `author`, `date`, `text`, `quoted_text`."""
    return DocxEngine.extract_docx_comments(docx_path)


def render_mail_merge(
    template_md: str,
    records: List[Dict[str, Any]],
    output_dir: str,
    fmt: str = "docx",
    filename_field: Optional[str] = None,
    title: str = "Document",
    author: str = "",
) -> List[str]:
    """Batch-render a Mail Merge template across `records` to `.docx`, `.odt`, or `.md`.

    Strictly enforces `PathSecurity.sanitize_filename` and `PathSecurity.safe_join` so no
    record value (e.g. `../../etc/passwd`, Windows device names, or symlinks) can escape `output_dir`.
    """
    norm_fmt = (fmt or "docx").strip().lower()
    if norm_fmt == "markdown":
        norm_fmt = "md"
    if norm_fmt not in ("docx", "odt", "md"):
        raise ValueError(f"Unsupported mail merge format: {fmt!r} (expected 'docx', 'odt', or 'md').")
    if not output_dir or not str(output_dir).strip():
        raise ValueError("output_dir must not be empty.")

    os.makedirs(output_dir, exist_ok=True)
    out_real = os.path.realpath(os.path.abspath(output_dir))
    merged_docs = DocxEngine.mail_merge(template_md or "", list(records or []))
    created: List[str] = []
    used_names = set()

    for idx, (merged_md, rec) in enumerate(zip(merged_docs, records or []), 1):
        raw_stem = ""
        if filename_field and isinstance(rec, dict):
            raw_val = rec.get(filename_field)
            if raw_val is not None and str(raw_val).strip():
                raw_stem = str(raw_val).strip()
        if not raw_stem:
            raw_stem = f"record_{idx:03d}"

        # Strip duplicate target extension before strict filename sanitization
        low_ext = f".{norm_fmt}"
        if raw_stem.lower().endswith(low_ext):
            raw_stem = raw_stem[: -len(low_ext)]

        safe_stem = PathSecurity.sanitize_filename(raw_stem)
        # Defuse any embedded '..' tokens inside filename stems
        safe_stem = re.sub(r"\.{2,}", "_", safe_stem).strip(" ._") or f"record_{idx:03d}"
        fname = PathSecurity.sanitize_filename(f"{safe_stem}.{norm_fmt}")
        suffix_n = 2
        while fname.lower() in used_names:
            fname = PathSecurity.sanitize_filename(f"{safe_stem}_{idx:03d}_{suffix_n}.{norm_fmt}")
            suffix_n += 1
        used_names.add(fname.lower())

        fpath = PathSecurity.safe_join(out_real, fname)
        rec_title = str(rec.get(filename_field) or title) if (filename_field and isinstance(rec, dict)) else title
        if norm_fmt == "md":
            atomic_write(fpath, merged_md)
        elif norm_fmt == "odt":
            from .odt_export import OdtExporter

            OdtExporter.export_odt(merged_md, fpath, title=rec_title, author=author)
        else:
            DocxEngine.export_docx(merged_md, fpath, title=rec_title, author=author or "Author")
        created.append(fpath)

    return created


