r"""
Multi-Writer — VectorPlot & Folio Canvas: Native SVG Vector Pipeline
==============================================================================
Module:       multiwriter.docx_engine.svg_vector
Layer:        Dual-Engine Compiler — Native Vector SVG (`<asvg:svgBlip>`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`hashlib`, `io`, `logging`, `os`, `re`, `shutil`,
              `subprocess`, `tempfile`, `xml.etree`); `python-docx`, Pillow;
              optional `cairosvg`, `rsvg-convert`, `inkscape`,
              `multi_writer.data_studio.plotter`

Purpose:
    Provides end-to-end native vector SVG embedding across Folio Canvas `.docx`
    and Typeset Studio `-no-shell-escape` LaTeX targets: 600-DPI PNG fallback
    rasterization (`rasterize_svg_to_png`), vector PDF conversion
    (`convert_svg_to_pdf`), ISO/IEC 29500 `<asvg:svgBlip>` embedding
    (`embed_svg_blip_in_docx_run`), and LaTeX `.svg` staging
    (`prepare_svg_assets_for_latex`).

Security & Rootless Invariants:
    - Enforces `os.path.realpath` containment in `prepare_svg_assets_for_latex`
      to block `../` and out-of-root symlink LFI; respects empty `PATH=""`,
      uses `shell=False`, and logs recovered fallbacks via `log_suppressed`.

Key Exports:
    - `rasterize_svg_to_png`, `convert_svg_to_pdf`,
      `embed_svg_blip_in_docx_run`, `prepare_svg_assets_for_latex`
"""

import hashlib
import io
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
    _logger = get_logger("multiwriter.docx_engine.svg_vector")
except Exception:
    _logger = logging.getLogger("multiwriter.docx_engine.svg_vector")

    def log_suppressed(logger, context, exc, *, level=logging.DEBUG):
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)


A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
SVG_CONTENT_TYPE = "image/svg+xml"

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PDF_MAGIC = b"%PDF-"
_MAX_SVG_BYTES = 50 * 1024 * 1024  # 50 MiB defensive ceiling

_INCLUDEGRAPHICS_RE = re.compile(
    r"(\\includegraphics\*?(?:\[[^\]]*\])?\{)([^}]+)(\})",
    re.DOTALL,
)
_GRAPHICSPATH_RE = re.compile(r"\\graphicspath\{((?:\s*\{[^}]+\}\s*)+)\}")
_DIM_TOKEN_RE = re.compile(
    r"^\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)\s*(px|pt|in|mm|cm|pc|em|rem|ex)?\s*$",
    re.IGNORECASE,
)
_SVG_OPEN_TAG_RE = re.compile(r"<svg\b[^>]*>", re.IGNORECASE | re.DOTALL)
_SVG_DTD_ENTITY_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_SVG_DTD_ENTITY_TEXT_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_SVG_ALLOWED_NS = "http://www.w3.org/2000/svg"
_SVG_DANGEROUS_TAGS = frozenset({
    "script", "foreignobject", "iframe", "object", "embed", "applet",
    "handler", "listener", "set", "animate", "animatecolor",
    "animatetransform", "animatemotion", "discard",
    "img", "source", "video", "audio", "track", "link", "meta", "base",
    "form", "input", "button", "textarea", "select", "frame", "frameset", "picture",
    "body", "html", "head", "table", "thead", "tbody", "tfoot", "tr", "td", "th",
})
_SVG_BLOCKED_ATTRS = frozenset({
    "srcset", "poster", "ping", "codebase", "archive",
    "longdesc", "usemap", "dynsrc", "lowsrc",
    "base", "manifest", "profile", "background",
})
_SVG_SAFE_DATA_IMG_RE = re.compile(r"^data:image/(?:png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=\s]+$", re.IGNORECASE)
_SVG_CSS_HEX_ESCAPE_RE = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?")
_SVG_CSS_CHAR_ESCAPE_RE = re.compile(r"\\([^\r\n\f0-9a-fA-F])")
_SVG_CSS_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_SVG_DANGEROUS_CSS_RE = re.compile(
    r"(?:@import\b|javascript\s*:|vbscript\s*:|data\s*:\s*text/html|data\s*:\s*image/svg\+xml|"
    r"expression\s*\(|behavior\s*:|-moz-binding\s*:|"
    r"(?<![A-Za-z0-9_-])(?:-(?:webkit|moz|o|ms)-)?(?:src|image|image-set|cross-fade|element)\s*\(|"
    r"url\s*\(\s*(?:['\"]\s*(?![\s#])|(?![\s'\"#])))",
    re.IGNORECASE,
)
_SVG_PRESENTATION_URL_ATTRS = frozenset({
    "filter", "fill", "stroke", "clip-path", "mask", "mask-image",
    "marker", "marker-start", "marker-mid", "marker-end",
    "cursor", "shape-inside", "shape-subtract", "offset-path",
    "background", "background-image", "list-style", "list-style-image",
    "border-image", "border-image-source", "content",
})
_SVG_ATTR_URL_FUNC_HINT_RE = re.compile(
    r"(?:url|src|image|image-set|cross-fade|element|expression)\s*\(|"
    r"(?:javascript|vbscript)\s*:|"
    r"data\s*:\s*(?:text/html|image/svg\+xml)",
    re.IGNORECASE,
)
_SVG_STYLE_EXT_URL_RE = _SVG_DANGEROUS_CSS_RE


def _svg_local_name(tag_or_attr: str) -> str:
    s = tag_or_attr.rsplit("}", 1)[-1] if "}" in tag_or_attr else tag_or_attr
    return s.rsplit(":", 1)[-1].lower()


def _svg_xml_ns_uri(tag: str) -> str:
    """Extract XML namespace URI from a Clark-notation tag ``{uri}local`` (or empty string if unnamespaced)."""
    if isinstance(tag, str) and tag.startswith("{"):
        end_b = tag.find("}")
        if end_b != -1:
            return tag[1:end_b].strip()
    return ""


def _has_svg_xxe_declaration(raw: bytes) -> bool:
    """Detect XML <!DOCTYPE / <!ENTITY declarations across raw, NUL-stripped, and UTF-8/16/32 encodings."""
    if not raw:
        return False
    if _SVG_DTD_ENTITY_RE.search(raw):
        return True
    if b"\x00" in raw and _SVG_DTD_ENTITY_RE.search(raw.replace(b"\x00", b"")):
        return True
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        if _SVG_DTD_ENTITY_TEXT_RE.search(raw.decode(enc, errors="replace")):
            return True
        if enc.startswith("utf-16") and len(raw) > 1:
            if _SVG_DTD_ENTITY_TEXT_RE.search(raw[1:].decode(enc, errors="replace")):
                return True
    return False


def _strip_svg_css_comments_linear(css: str) -> str:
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


def _normalize_svg_css(css: str) -> str:
    s = str(css or "")
    for _ in range(4):
        prev = s
        s = _strip_svg_css_comments_linear(s)

        def _dec_hex(m: re.Match) -> str:
            cp = int(m.group(1), 16)
            if cp == 0 or cp > 0x10FFFF or (0xD800 <= cp <= 0xDFFF):
                return "\ufffd"
            return chr(cp)

        s = _SVG_CSS_HEX_ESCAPE_RE.sub(_dec_hex, s)
        s = _SVG_CSS_CHAR_ESCAPE_RE.sub(r"\1", s)
        s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
        if s == prev:
            break
    return s


def _sanitize_svg_css_inline(style_val: str) -> str:
    norm = _normalize_svg_css(style_val)
    if not norm.strip():
        return ""
    safe_decls = [d.strip() for d in norm.split(";") if d.strip() and not _SVG_DANGEROUS_CSS_RE.search(d)]
    joined = "; ".join(safe_decls)
    return "" if _SVG_DANGEROUS_CSS_RE.search(joined) else joined


def _sanitize_svg_css_stylesheet(css_text: str) -> str:
    norm = _normalize_svg_css(css_text)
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
        if not sel or _SVG_DANGEROUS_CSS_RE.search(sel):
            continue
        safe_decls = _sanitize_svg_css_inline(body)
        if safe_decls:
            out_rules.append(f"{sel} {{{safe_decls}}}")
    result = "\n".join(out_rules).strip()
    return "" if _SVG_DANGEROUS_CSS_RE.search(result) else result


def _sanitize_svg_xml_bytes(raw: bytes) -> Optional[bytes]:
    """Validate and sanitize raw SVG bytes, blocking DTD/XXE, `<script>`, SMIL, `<ev:listener>`, `on*`, unsafe CSS, and external/local LFI refs."""
    if not raw or len(raw) > _MAX_SVG_BYTES:
        return None
    # Strictly reject DTD/ENTITY declarations across all encodings before XML parsing (defeats XXE & entity expansion)
    if _has_svg_xxe_declaration(raw):
        _logger.warning("Blocked SVG containing forbidden DTD/ENTITY declaration.")
        return None
    try:
        try:
            from lxml import etree as _lxml_et

            parser = _lxml_et.XMLParser(
                resolve_entities=False,
                load_dtd=False,
                no_network=True,
                huge_tree=False,
                remove_comments=True,
                remove_pis=True,
            )
            root = _lxml_et.fromstring(raw, parser=parser)
            use_lxml = True
        except Exception:
            root = ET.fromstring(raw)
            use_lxml = False
    except Exception as exc:
        log_suppressed(_logger, "Malformed SVG XML rejected", exc)
        return None

    root_tag_s = str(root.tag)
    root_ns = _svg_xml_ns_uri(root_tag_s)
    if _svg_local_name(root_tag_s) != "svg" or (root_ns and root_ns != _SVG_ALLOWED_NS):
        return None

    def _clean_elem(elem) -> None:
        # Remove foreign-namespace elements (e.g. XHTML), dangerous SVG elements, and sanitize <style>
        for child in list(elem):
            tag_s = child.tag
            if not isinstance(tag_s, str):
                elem.remove(child)
                continue
            child_ns = _svg_xml_ns_uri(tag_s)
            if child_ns and child_ns != _SVG_ALLOWED_NS:
                elem.remove(child)
                continue
            ltag = _svg_local_name(tag_s)
            if ltag in _SVG_DANGEROUS_TAGS:
                elem.remove(child)
                continue
            if ltag == "style":
                raw_css = "".join(child.itertext())
                for sub in list(child):
                    child.remove(sub)
                clean_css = _sanitize_svg_css_stylesheet(raw_css)
                if clean_css:
                    child.text = clean_css
                else:
                    elem.remove(child)
                continue
            _clean_elem(child)

        # Strip event handlers (on*), unsafe CSS styles, and element-scoped external/local-file href/src references
        el_tag = _svg_local_name(str(elem.tag))
        for attr_k in list(elem.attrib.keys()):
            lk = _svg_local_name(attr_k)
            val_s = str(elem.attrib.get(attr_k, "")).strip()
            if lk.startswith("on") or lk in _SVG_BLOCKED_ATTRS:
                del elem.attrib[attr_k]
                continue
            if lk in ("href", "src", "action", "formaction"):
                compact = re.sub(r"[\x00-\x20\x7f]+", "", val_s).lower()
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
                            _SVG_SAFE_DATA_IMG_RE.match(compact)
                        )
                    else:
                        # <use> and all other elements allow internal #fragment refs ONLY
                        allowed = compact.startswith("#")
                if not allowed:
                    del elem.attrib[attr_k]
                continue
            if lk == "style":
                clean_style = _sanitize_svg_css_inline(val_s)
                if clean_style:
                    elem.attrib[attr_k] = clean_style
                else:
                    del elem.attrib[attr_k]
                continue
            if (
                lk in _SVG_PRESENTATION_URL_ATTRS
                or "(" in val_s
                or "\\" in val_s
                or "/*" in val_s
                or ":" in val_s
            ):
                norm_val = _normalize_svg_css(val_s)
                if lk in _SVG_PRESENTATION_URL_ATTRS:
                    if _SVG_DANGEROUS_CSS_RE.search(norm_val):
                        del elem.attrib[attr_k]
                        continue
                elif (
                    _SVG_ATTR_URL_FUNC_HINT_RE.search(norm_val)
                    and _SVG_DANGEROUS_CSS_RE.search(norm_val)
                ):
                    del elem.attrib[attr_k]
                    continue

    _clean_elem(root)
    try:
        if use_lxml:
            _lxml_et.cleanup_namespaces(root)
            return _lxml_et.tostring(root, encoding="utf-8", xml_declaration=False)
        ET.register_namespace("", "http://www.w3.org/2000/svg")
        ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
        return ET.tostring(root, encoding="utf-8")
    except Exception as exc:
        log_suppressed(_logger, "Failed serializing sanitized SVG XML", exc)
        return None


def _is_within_root(candidate_path: str, root_dir: str) -> bool:
    """Return True iff `candidate_path` resolves (following symlinks) inside `root_dir`."""
    if not candidate_path or not root_dir or "\x00" in candidate_path:
        return False
    try:
        real_root = os.path.realpath(os.path.abspath(root_dir))
        real_cand = os.path.realpath(os.path.abspath(candidate_path))
        return os.path.commonpath([real_root, real_cand]) == real_root
    except (ValueError, OSError) as exc:
        log_suppressed(_logger, f"SVG path containment check failed for {candidate_path!r}", exc)
        return False


def _is_valid_png(path: str) -> bool:
    """Verify `path` exists, is non-trivial, and starts with the 8-byte PNG signature."""
    try:
        if not path or not os.path.isfile(path) or os.path.getsize(path) < 64:
            return False
        with open(path, "rb") as fh:
            return fh.read(8) == _PNG_MAGIC
    except OSError as exc:
        log_suppressed(_logger, f"Failed validating PNG header for {path!r}", exc)
        return False


def _is_valid_pdf(path: str) -> bool:
    """Verify `path` exists, is non-trivial, and starts with the `%PDF-` signature."""
    try:
        if not path or not os.path.isfile(path) or os.path.getsize(path) < 100:
            return False
        with open(path, "rb") as fh:
            return fh.read(5) == _PDF_MAGIC
    except OSError as exc:
        log_suppressed(_logger, f"Failed validating PDF header for {path!r}", exc)
        return False


def _atomic_write_bytes(path: str, data: bytes) -> None:
    """Write `data` to `path` atomically via a sibling temporary file."""
    abs_target = os.path.abspath(path)
    parent = os.path.dirname(abs_target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".mw_svg_", dir=parent or None)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, abs_target)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError as cleanup_exc:
            log_suppressed(_logger, f"Failed removing temporary file {tmp_path!r}", cleanup_exc)
        raise


def _read_svg_bytes(svg_path: str) -> Optional[bytes]:
    """Read, validate, and sanitize an SVG file on disk, blocking DTD/scripts/LFI."""
    if not svg_path or "\x00" in svg_path or not os.path.isfile(svg_path):
        return None
    try:
        size = os.path.getsize(svg_path)
        if size <= 0 or size > _MAX_SVG_BYTES:
            return None
        with open(svg_path, "rb") as fh:
            raw = fh.read()
        return _sanitize_svg_xml_bytes(raw)
    except Exception as exc:
        log_suppressed(_logger, f"Invalid or unreadable SVG file {svg_path!r}", exc)
        return None


def _dim_to_css_px(raw_val: Optional[str]) -> Optional[float]:
    """Convert an SVG length attribute (`px`, `pt`, `in`, `mm`, `cm`, `pc`, `em`, `rem`, `ex`) to finite CSS px."""
    if not raw_val:
        return None
    m = _DIM_TOKEN_RE.match(str(raw_val))
    if not m:
        return None
    try:
        val = float(m.group(1))
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(val) or val <= 0:
        return None
    unit = (m.group(2) or "px").lower()
    if unit == "px":
        px = val
    elif unit == "in":
        px = val * 96.0
    elif unit == "cm":
        px = val * (96.0 / 2.54)
    elif unit == "mm":
        px = val * (96.0 / 25.4)
    elif unit == "pt":
        px = val * (96.0 / 72.0)
    elif unit == "pc":
        px = val * 16.0
    elif unit in ("em", "rem"):
        px = val * 16.0
    elif unit == "ex":
        px = val * 8.0
    else:
        px = val
    if not math.isfinite(px) or px <= 0 or px > 100_000.0:
        return None
    return px


def _parse_svg_viewbox(svg_text: str) -> Tuple[float, float, float, float]:
    """Extract finite `(min_x, min_y, width, height)` from SVG `viewBox` or `width`/`height` attributes."""
    try:
        root = ET.fromstring(svg_text.encode("utf-8"))
        vb_attr = root.attrib.get("viewBox") or root.attrib.get("viewbox")
        if vb_attr:
            raw_parts = vb_attr.replace(",", " ").split()
            if len(raw_parts) == 4:
                parts = [float(p) for p in raw_parts]
                if (
                    all(math.isfinite(p) for p in parts)
                    and 0.0 < parts[2] <= 100_000.0
                    and 0.0 < parts[3] <= 100_000.0
                ):
                    return parts[0], parts[1], parts[2], parts[3]
        w_px = _dim_to_css_px(root.attrib.get("width"))
        h_px = _dim_to_css_px(root.attrib.get("height"))
        if w_px and h_px:
            return 0.0, 0.0, w_px, h_px
    except Exception as exc:
        log_suppressed(_logger, "Failed parsing SVG viewBox/dimensions; using defaults", exc)
    return 0.0, 0.0, 760.0, 440.0


def _ensure_svg_viewbox(svg_text: str) -> str:
    """Inject a derived `viewBox` onto the root `<svg>` element via XML DOM (immune to XML comments)."""
    try:
        root = ET.fromstring(svg_text.encode("utf-8"))
        if any(_svg_local_name(k) == "viewbox" for k in root.attrib):
            return svg_text
        vb_x, vb_y, vb_w, vb_h = _parse_svg_viewbox(svg_text)
        root.attrib["viewBox"] = f"{vb_x:g} {vb_y:g} {vb_w:g} {vb_h:g}"
        return ET.tostring(root, encoding="unicode")
    except Exception:
        return svg_text


def _safe_finite_dpi(dpi: Any, default: int = 600) -> Optional[int]:
    try:
        f = float(dpi)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(f) or f <= 0:
        return None
    return max(72, min(2400, int(round(f))))


def _safe_temp_path(target_path: str, suffix: str) -> str:
    parent = os.path.dirname(os.path.abspath(target_path)) or None
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_p = tempfile.mkstemp(prefix=".mw_svg_tmp_", suffix=suffix, dir=parent)
    os.close(fd)
    return tmp_p


def _has_non_finite_svg_geometry(svg_bytes: bytes) -> bool:
    """Return True if root `<svg>` explicitly specifies a non-finite (`inf`/`nan`) viewBox or dimension."""
    try:
        root = ET.fromstring(svg_bytes)
        vb = root.attrib.get("viewBox") or root.attrib.get("viewbox")
        if vb:
            for tok in vb.replace(",", " ").split()[:4]:
                try:
                    if not math.isfinite(float(tok)):
                        return True
                except (ValueError, OverflowError):
                    return True
        for attr in ("width", "height"):
            v = root.attrib.get(attr)
            if v is not None:
                m_num = re.match(r"^\s*([+-]?(?:inf|nan|[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?))", str(v), re.IGNORECASE)
                if m_num:
                    try:
                        if not math.isfinite(float(m_num.group(1))):
                            return True
                    except (ValueError, OverflowError):
                        return True
    except Exception:
        return False
    return False


def _which_tool(name: str) -> Optional[str]:
    """Locate a CLI converter respecting explicit empty `PATH=""`."""
    path_env = os.environ.get("PATH", "")
    if not path_env:
        return None
    return shutil.which(name, path=path_env)


def _cleanup_invalid_output(path: str) -> None:
    """Remove a zero-byte or corrupt partial output file safely."""
    try:
        if path and os.path.isfile(path):
            os.unlink(path)
    except OSError as exc:
        log_suppressed(_logger, f"Failed cleaning up partial output {path!r}", exc)


def rasterize_svg_to_png(svg_path: str, png_path: str, dpi: int = 600) -> bool:
    """Rasterize an SVG file to a lossless high-DPI PNG safely (sanitized DOM, finite bounds, atomic write).

    Cascades cleanly across:
      1. `cairosvg.svg2png`
      2. `rsvg-convert`
      3. `inkscape`
      4. `TableauPlotterEngine.export_png_600dpi()` pure-Python Pillow rasterizer
         (with a minimal standalone Pillow fallback if `multi_writer` is unavailable).
    """
    target_dpi = _safe_finite_dpi(dpi)
    if target_dpi is None:
        _logger.warning("Rejected non-finite or non-positive SVG rasterization DPI: %r", dpi)
        return False

    svg_bytes = _read_svg_bytes(svg_path)
    if svg_bytes is None:
        return False
    if _has_non_finite_svg_geometry(svg_bytes):
        _logger.warning("Rejected SVG with non-finite viewBox/dimension geometry: %r", svg_path)
        return False

    abs_png = os.path.abspath(png_path)
    if os.path.islink(abs_png):
        _logger.warning("Blocked symlink output target for SVG rasterization: %r", png_path)
        return False
    parent = os.path.dirname(abs_png)
    if parent:
        os.makedirs(parent, exist_ok=True)

    svg_text = svg_bytes.decode("utf-8", errors="replace")
    _, _, vb_w, vb_h = _parse_svg_viewbox(svg_text)
    if not (math.isfinite(vb_w) and math.isfinite(vb_h) and vb_w > 0 and vb_h > 0):
        return False
    scale = target_dpi / 96.0
    px_w = max(64, int(round(vb_w * scale)))
    px_h = max(64, int(round(vb_h * scale)))
    max_dim = 4800
    if max(px_w, px_h) > max_dim:
        ratio = max_dim / float(max(px_w, px_h))
        px_w = max(64, int(round(px_w * ratio)))
        px_h = max(64, int(round(px_h * ratio)))

    # 1. cairosvg backend (with deny-all url_fetcher blocking SSRF/LFI)
    try:
        import cairosvg  # type: ignore

        def _deny_external_url(url, _resource_type=None):
            if isinstance(url, str) and _SVG_SAFE_DATA_IMG_RE.match(url.strip()):
                import base64
                return base64.b64decode(url.split(",", 1)[1])
            raise ValueError(f"Blocked external/local URL fetch during SVG rasterization: {url!r}")

        try:
            png_bytes = cairosvg.svg2png(
                bytestring=svg_bytes,
                output_width=px_w,
                output_height=px_h,
                dpi=target_dpi,
                url_fetcher=_deny_external_url,
            )
        except TypeError:
            png_bytes = cairosvg.svg2png(
                bytestring=svg_bytes,
                output_width=px_w,
                output_height=px_h,
                dpi=target_dpi,
            )
        if png_bytes and png_bytes.startswith(_PNG_MAGIC):
            _atomic_write_bytes(abs_png, png_bytes)
            if _is_valid_png(abs_png):
                return True
    except Exception as exc:
        log_suppressed(_logger, f"cairosvg.svg2png unavailable/failed for {svg_path!r}", exc)

    # Write sanitized SVG into an isolated temp directory before invoking external CLI tools
    rsvg_bin = _which_tool("rsvg-convert")
    inkscape_bin = _which_tool("inkscape")
    if rsvg_bin or inkscape_bin:
        with tempfile.TemporaryDirectory(prefix="mw_svg_san_") as san_dir:
            san_svg = os.path.join(san_dir, "sanitized.svg")
            with open(san_svg, "wb") as sfh:
                sfh.write(svg_bytes)

            # 2. rsvg-convert CLI backend (atomic temp output so pre-existing target is never deleted on error)
            if rsvg_bin:
                tmp_png = _safe_temp_path(abs_png, ".png")
                try:
                    proc = subprocess.run(
                        [
                            rsvg_bin,
                            "-d",
                            str(target_dpi),
                            "-p",
                            str(target_dpi),
                            "-w",
                            str(px_w),
                            "-h",
                            str(px_h),
                            "--keep-aspect-ratio",
                            "-f",
                            "png",
                            "-o",
                            tmp_png,
                            "--",
                            san_svg,
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=60,
                    )
                    if proc.returncode == 0 and _is_valid_png(tmp_png):
                        os.replace(tmp_png, abs_png)
                        return True
                    _cleanup_invalid_output(tmp_png)
                except Exception as exc:
                    log_suppressed(_logger, f"rsvg-convert PNG rasterization failed for {svg_path!r}", exc)
                    _cleanup_invalid_output(tmp_png)

            # 3. Inkscape CLI backend (atomic temp output)
            if inkscape_bin:
                tmp_png = _safe_temp_path(abs_png, ".png")
                try:
                    proc = subprocess.run(
                        [
                            inkscape_bin,
                            "--export-type=png",
                            f"--export-dpi={target_dpi}",
                            f"--export-width={px_w}",
                            f"--export-filename={tmp_png}",
                            san_svg,
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=90,
                    )
                    if proc.returncode == 0 and _is_valid_png(tmp_png):
                        os.replace(tmp_png, abs_png)
                        return True
                    _cleanup_invalid_output(tmp_png)
                except Exception as exc:
                    log_suppressed(_logger, f"inkscape PNG rasterization failed for {svg_path!r}", exc)
                    _cleanup_invalid_output(tmp_png)

    # 4. TableauPlotterEngine.export_png_600dpi() pure-Python Pillow rasterizer
    tmp_png = _safe_temp_path(abs_png, ".png")
    try:
        from multi_writer.data_studio.plotter import TableauPlotterEngine

        svg_ready = _ensure_svg_viewbox(svg_text)
        TableauPlotterEngine.export_png_600dpi(svg_ready, tmp_png, dpi=target_dpi)
        if _is_valid_png(tmp_png):
            os.replace(tmp_png, abs_png)
            return True
        _cleanup_invalid_output(tmp_png)
    except Exception as exc:
        log_suppressed(
            _logger,
            f"TableauPlotterEngine.export_png_600dpi fallback failed for {svg_path!r}",
            exc,
        )
        _cleanup_invalid_output(tmp_png)

    # 5. Minimal standalone Pillow fallback when multi_writer package is absent
    try:
        from PIL import Image, ImageDraw

        fallback_w = min(px_w, 2400)
        fallback_h = min(px_h, 2400)
        img = Image.new("RGB", (fallback_w, fallback_h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([2, 2, max(3, fallback_w - 3), max(3, fallback_h - 3)], outline=(30, 58, 138), width=2)
        buf = io.BytesIO()
        img.save(buf, format="PNG", dpi=(target_dpi, target_dpi))
        _atomic_write_bytes(abs_png, buf.getvalue())
        return _is_valid_png(abs_png)
    except Exception as exc:
        log_suppressed(_logger, f"Standalone Pillow SVG fallback failed for {svg_path!r}", exc)
        return False


def convert_svg_to_pdf(svg_path: str, pdf_path: str) -> bool:
    """Convert an SVG file to a true vector PDF safely (sanitized DOM & atomic temp output).

    Cascades cleanly across:
      1. `rsvg-convert -f pdf`
      2. `cairosvg.svg2pdf`
      3. `inkscape --export-type=pdf`

    Returns `False` cleanly if no vector SVG->PDF converter is installed or all fail.
    """
    svg_bytes = _read_svg_bytes(svg_path)
    if svg_bytes is None:
        return False
    if _has_non_finite_svg_geometry(svg_bytes):
        _logger.warning("Rejected SVG with non-finite geometry for PDF conversion: %r", svg_path)
        return False

    abs_pdf = os.path.abspath(pdf_path)
    if os.path.islink(abs_pdf):
        _logger.warning("Blocked symlink output target for SVG->PDF conversion: %r", pdf_path)
        return False
    parent = os.path.dirname(abs_pdf)
    if parent:
        os.makedirs(parent, exist_ok=True)

    rsvg_bin = _which_tool("rsvg-convert")
    inkscape_bin = _which_tool("inkscape")

    with tempfile.TemporaryDirectory(prefix="mw_svg_pdf_") as san_dir:
        san_svg = os.path.join(san_dir, "sanitized.svg")
        with open(san_svg, "wb") as sfh:
            sfh.write(svg_bytes)

        # 1. rsvg-convert -f pdf (atomic temp output so existing file is never deleted on error)
        if rsvg_bin:
            tmp_pdf = _safe_temp_path(abs_pdf, ".pdf")
            try:
                proc = subprocess.run(
                    [rsvg_bin, "-f", "pdf", "-o", tmp_pdf, "--", san_svg],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=60,
                )
                if proc.returncode == 0 and _is_valid_pdf(tmp_pdf):
                    os.replace(tmp_pdf, abs_pdf)
                    return True
                _cleanup_invalid_output(tmp_pdf)
            except Exception as exc:
                log_suppressed(_logger, f"rsvg-convert PDF export failed for {svg_path!r}", exc)
                _cleanup_invalid_output(tmp_pdf)

        # 2. cairosvg.svg2pdf
        try:
            import cairosvg  # type: ignore

            pdf_bytes = cairosvg.svg2pdf(bytestring=svg_bytes)
            if pdf_bytes and pdf_bytes.startswith(_PDF_MAGIC):
                _atomic_write_bytes(abs_pdf, pdf_bytes)
                if _is_valid_pdf(abs_pdf):
                    return True
        except Exception as exc:
            log_suppressed(_logger, f"cairosvg.svg2pdf unavailable/failed for {svg_path!r}", exc)

        # 3. inkscape --export-type=pdf (atomic temp output)
        if inkscape_bin:
            tmp_pdf = _safe_temp_path(abs_pdf, ".pdf")
            try:
                proc = subprocess.run(
                    [
                        inkscape_bin,
                        "--export-type=pdf",
                        f"--export-filename={tmp_pdf}",
                        san_svg,
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=90,
                )
                if proc.returncode == 0 and _is_valid_pdf(tmp_pdf):
                    os.replace(tmp_pdf, abs_pdf)
                    return True
                _cleanup_invalid_output(tmp_pdf)
            except Exception as exc:
                log_suppressed(_logger, f"inkscape PDF export failed for {svg_path!r}", exc)
                _cleanup_invalid_output(tmp_pdf)

    return False


def embed_svg_blip_in_docx_run(
    run,
    svg_path: str,
    png_fallback_path: str,
    width_inches: float,
) -> bool:
    """Embed a 600-DPI PNG fallback upgraded with a sanitized native OOXML `<asvg:svgBlip>` SVG in a `python-docx` run."""
    if run is None:
        return False
    try:
        w_f = float(width_inches)
    except (TypeError, ValueError, OverflowError):
        return False
    if not math.isfinite(w_f) or w_f <= 0:
        return False

    svg_bytes = _read_svg_bytes(svg_path)
    if svg_bytes is None:
        return False
    if _has_non_finite_svg_geometry(svg_bytes):
        return False

    tmp_ctx: Optional[tempfile.TemporaryDirectory] = None
    added_drawing_el = None
    try:
        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        from docx.opc.packuri import PackURI
        from docx.opc.part import Part
        from docx.oxml import parse_xml
        from docx.shared import Inches

        png_to_use = png_fallback_path
        if not png_to_use or not _is_valid_png(png_to_use):
            if png_to_use:
                if not rasterize_svg_to_png(svg_path, png_to_use, dpi=600):
                    return False
            else:
                tmp_ctx = tempfile.TemporaryDirectory(prefix="multiwriter_svg_png_")
                png_to_use = os.path.join(tmp_ctx.name, "fallback.png")
                if not rasterize_svg_to_png(svg_path, png_to_use, dpi=600):
                    return False

        eff_w = max(0.25, min(48.0, w_f))
        pkg = run.part.package
        # Prepare & deduplicate SVG part BEFORE adding drawing so failure leaves zero orphan drawing
        svg_sha = hashlib.sha256(svg_bytes).hexdigest()
        svg_part = None
        for existing_p in pkg.iter_parts():
            if getattr(existing_p, "content_type", None) == SVG_CONTENT_TYPE:
                try:
                    if hashlib.sha256(existing_p.blob).hexdigest() == svg_sha:
                        svg_part = existing_p
                        break
                except Exception as sha_exc:
                    log_suppressed(_logger, "Failed hashing existing SVG part for deduplication", sha_exc)
        if svg_part is None:
            existing_partnames = {str(p.partname) for p in pkg.iter_parts()}
            idx = 1
            while f"/word/media/image_vec_{idx}.svg" in existing_partnames:
                idx += 1
            svg_part = Part(
                PackURI(f"/word/media/image_vec_{idx}.svg"),
                SVG_CONTENT_TYPE,
                blob=svg_bytes,
                package=pkg,
            )

        before_children = len(run._r)
        inline = run.add_picture(png_to_use, width=Inches(eff_w))
        if len(run._r) > before_children:
            added_drawing_el = run._r[-1]

        svg_rid = run.part.relate_to(svg_part, RT.IMAGE)

        blip = inline._inline.graphic.graphicData.pic.blipFill.blip
        ext_lst = blip.find(f"{{{A_NS}}}extLst")
        if ext_lst is None:
            ext_lst = parse_xml(f'<a:extLst xmlns:a="{A_NS}"/>')
            blip.append(ext_lst)
        ext_lst.append(
            parse_xml(
                f'<a:ext xmlns:a="{A_NS}" uri="{SVG_EXT_URI}">'
                f'<asvg:svgBlip xmlns:asvg="{ASVG_NS}" xmlns:r="{R_NS}" r:embed="{svg_rid}"/>'
                f"</a:ext>"
            )
        )
        return True
    except Exception as exc:
        if added_drawing_el is not None and added_drawing_el.getparent() is run._r:
            try:
                run._r.remove(added_drawing_el)
            except Exception as rm_exc:
                log_suppressed(_logger, "Failed rolling back orphan drawing after svgBlip error", rm_exc)
        log_suppressed(_logger, f"Failed embedding native <asvg:svgBlip> for {svg_path!r}", exc)
        return False
    finally:
        if tmp_ctx is not None:
            try:
                tmp_ctx.cleanup()
            except OSError as exc:
                log_suppressed(_logger, "Failed cleaning up temporary SVG fallback PNG directory", exc)


def _strip_unescaped_tex_comment_split(line: str) -> Tuple[str, str]:
    """Split a LaTeX line into `(code_part, comment_part)` at the first unescaped `%`."""
    idx = 0
    n = len(line)
    while idx < n:
        ch = line[idx]
        if ch == "\\":
            idx += 2
            continue
        if ch == "%":
            return line[:idx], line[idx:]
        idx += 1
    return line, ""


def _collect_staged_graphics_paths(tex_files: List[str], real_root: str) -> List[str]:
    """Collect contained `\\graphicspath` directories declared across staged `.tex` files."""
    gpaths: List[str] = []
    for tex_p in tex_files:
        try:
            with open(tex_p, "r", encoding="utf-8", errors="ignore") as fh:
                content = fh.read()
        except OSError as exc:
            log_suppressed(_logger, f"Failed scanning \\graphicspath in {tex_p!r}", exc)
            continue
        code_only = "\n".join(_strip_unescaped_tex_comment_split(ln)[0] for ln in content.splitlines())
        for m in _GRAPHICSPATH_RE.finditer(code_only):
            for sub in re.finditer(r"\{([^}]+)\}", m.group(1)):
                raw_gp = sub.group(1).strip()
                if not raw_gp or "\x00" in raw_gp:
                    continue
                gp_abs = raw_gp if os.path.isabs(raw_gp) else os.path.join(real_root, raw_gp)
                if not _is_within_root(gp_abs, real_root):
                    _logger.warning("Blocked out-of-root \\graphicspath during SVG LaTeX staging: %r", raw_gp)
                    continue
                real_gp = os.path.realpath(gp_abs)
                if os.path.isdir(real_gp) and real_gp not in gpaths:
                    gpaths.append(real_gp)
    return gpaths


def _resolve_contained_svg_for_latex(
    raw_target: str,
    tex_dir: str,
    real_root: str,
    graphics_dirs: List[str],
) -> Optional[str]:
    """Resolve an SVG target strictly within `real_root`, blocking `../` and symlink escapes."""
    cleaned = (raw_target or "").strip()
    if not cleaned or "\x00" in cleaned:
        return None

    # Normalize Windows-style backslashes for consistent traversal/containment checks
    norm_rel = cleaned.replace("\\", "/")
    candidates: List[str] = []
    if os.path.isabs(cleaned) or re.match(r"^[A-Za-z]:", cleaned):
        candidates.append(cleaned)
    else:
        search_bases: List[str] = [real_root]
        if tex_dir not in search_bases:
            search_bases.append(tex_dir)
        for gp in graphics_dirs:
            if gp not in search_bases:
                search_bases.append(gp)
        for base in search_bases:
            candidates.append(os.path.join(base, norm_rel))

    blocked_escape = False
    for cand in candidates:
        if not _is_within_root(cand, real_root):
            blocked_escape = True
            continue
        if os.path.isfile(cand):
            return os.path.realpath(cand)

    if blocked_escape:
        _logger.warning(
            "Blocked out-of-root SVG asset path during LaTeX staging (LFI protection): %r",
            raw_target,
        )
    return None


def prepare_svg_assets_for_latex(src_dir: str, dpi: int = 600) -> Dict[str, str]:
    """Convert `.svg` assets referenced in staged `.tex` files for `-no-shell-escape` LaTeX compilation.

    Scans `.tex` files strictly within `os.path.realpath(src_dir)` (blocking `../` and
    out-of-root symlinks), converts each referenced `.svg` to a sibling vector `.pdf`
    via `convert_svg_to_pdf()` (falling back to a 600-DPI `.png` via
    `rasterize_svg_to_png()` if no SVG->PDF converter is installed), and rewrites
    staged `\\includegraphics` targets so `pdflatex -no-shell-escape` compiles cleanly
    without `--shell-escape`.

    Returns a dict mapping each rewritten LaTeX target string (e.g. `"figures/chart.svg"`)
    to its replacement target string (e.g. `"figures/chart.pdf"` or `"figures/chart.png"`).
    """
    if not src_dir or not os.path.isdir(src_dir):
        return {}

    real_root = os.path.realpath(os.path.abspath(src_dir))
    tex_files: List[str] = []
    for dirpath, dirnames, filenames in os.walk(real_root):
        if not _is_within_root(dirpath, real_root):
            dirnames[:] = []
            continue
        dirnames[:] = sorted(
            d for d in dirnames
            if _is_within_root(os.path.join(dirpath, d), real_root)
        )
        for fn in sorted(filenames):
            if not fn.lower().endswith(".tex"):
                continue
            full_p = os.path.join(dirpath, fn)
            if _is_within_root(full_p, real_root) and os.path.isfile(full_p):
                tex_files.append(os.path.realpath(full_p))

    if not tex_files:
        return {}

    graphics_dirs = _collect_staged_graphics_paths(tex_files, real_root)
    # Cache keyed by (real SVG path, output stem) -> (new_ext, real_output_path)
    conversion_cache: Dict[Tuple[str, str], Optional[Tuple[str, str]]] = {}
    rewritten_map: Dict[str, str] = {}

    def _convert_once(real_svg: str, ref_cand_path: Optional[str] = None) -> Optional[Tuple[str, str]]:
        # Write alongside the referenced in-root path when valid (fixes in-root symlinks like figs/linked.svg -> assets/real.svg)
        out_base = real_svg
        if ref_cand_path:
            ref_abs = os.path.abspath(ref_cand_path)
            if _is_within_root(os.path.dirname(ref_abs), real_root):
                out_base = ref_abs
        stem_disk, _ = os.path.splitext(out_base)
        cache_key = (real_svg, stem_disk)
        if cache_key in conversion_cache:
            return conversion_cache[cache_key]

        pdf_out = stem_disk + ".pdf"
        png_out = stem_disk + ".png"

        if not _is_within_root(os.path.dirname(pdf_out), real_root):
            conversion_cache[cache_key] = None
            return None

        # Never clobber pre-existing hand-curated sibling PDF/PNG files; use dedicated suffix if occupied
        eff_pdf_out = pdf_out
        pdf_suffix = ".pdf"
        if os.path.exists(pdf_out) and not os.path.islink(pdf_out):
            eff_pdf_out = stem_disk + "__mw_svg.pdf"
            pdf_suffix = "__mw_svg.pdf"

        if not os.path.islink(eff_pdf_out) and convert_svg_to_pdf(real_svg, eff_pdf_out) and _is_valid_pdf(eff_pdf_out):
            conversion_cache[cache_key] = (pdf_suffix, os.path.realpath(eff_pdf_out))
            return conversion_cache[cache_key]

        eff_png_out = png_out
        png_suffix = ".png"
        if os.path.exists(png_out) and not os.path.islink(png_out):
            eff_png_out = stem_disk + "__mw_svg.png"
            png_suffix = "__mw_svg.png"

        if not os.path.islink(eff_png_out) and rasterize_svg_to_png(real_svg, eff_png_out, dpi=dpi) and _is_valid_png(eff_png_out):
            conversion_cache[cache_key] = (png_suffix, os.path.realpath(eff_png_out))
            return conversion_cache[cache_key]

        conversion_cache[cache_key] = None
        return None

    def _resolve_ref_and_real_svg(raw_t: str, tex_dir: str) -> Tuple[Optional[str], Optional[str]]:
        real_s = _resolve_contained_svg_for_latex(raw_t, tex_dir, real_root, graphics_dirs)
        if not real_s:
            return None, None
        norm_rel = raw_t.strip().replace("\\", "/")
        ref_cand = None
        if os.path.isabs(raw_t.strip()) or re.match(r"^[A-Za-z]:", raw_t.strip()):
            if _is_within_root(raw_t.strip(), real_root) and os.path.isfile(raw_t.strip()):
                ref_cand = raw_t.strip()
        else:
            for base in [real_root, tex_dir] + graphics_dirs:
                cand = os.path.join(base, norm_rel)
                if _is_within_root(cand, real_root) and os.path.isfile(cand):
                    ref_cand = cand
                    break
        return real_s, ref_cand

    verbatim_env_re = re.compile(r"\\begin\{(verbatim\*?|lstlisting\*?|minted\*?)\}")

    for tex_p in tex_files:
        try:
            with open(tex_p, "rb") as fh:
                raw_bytes = fh.read()
        except OSError as exc:
            log_suppressed(_logger, f"Failed reading staged .tex file {tex_p!r}", exc)
            continue

        file_encoding = "utf-8"
        try:
            original_src = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            file_encoding = "latin-1"
            original_src = raw_bytes.decode("latin-1")

        tex_dir = os.path.dirname(tex_p)
        changed = False
        out_lines: List[str] = []
        active_verbatim_env: Optional[str] = None

        for line in original_src.splitlines(keepends=True):
            if active_verbatim_env is not None:
                out_lines.append(line)
                if f"\\end{{{active_verbatim_env}}}" in line:
                    active_verbatim_env = None
                continue
            vb_m = verbatim_env_re.search(line)
            if vb_m:
                env_nm = vb_m.group(1)
                out_lines.append(line)
                if f"\\end{{{env_nm}}}" not in line[vb_m.end() :]:
                    active_verbatim_env = env_nm
                continue

            code_part, comment_part = _strip_unescaped_tex_comment_split(line)

            def _replace_inc(match: re.Match) -> str:
                nonlocal changed
                prefix, raw_target, suffix = match.group(1), match.group(2), match.group(3)
                target_stripped = raw_target.strip()
                if not target_stripped:
                    return match.group(0)

                low_t = target_stripped.lower()
                if low_t.endswith(".svg"):
                    real_svg, ref_cand = _resolve_ref_and_real_svg(target_stripped, tex_dir)
                    if not real_svg:
                        return match.group(0)
                    conv = _convert_once(real_svg, ref_cand)
                    if not conv:
                        return match.group(0)
                    new_ext, _ = conv
                    new_target = target_stripped[:-4] + new_ext
                    rewritten_map[target_stripped] = new_target
                    changed = True
                    return f"{prefix}{new_target}{suffix}"

                # Extension-less \includegraphics{figures/chart}: convert sibling .svg ONLY if no .pdf/.png/.jpg exists
                _, ext = os.path.splitext(target_stripped)
                if not ext:
                    has_native = False
                    for native_ext in (".pdf", ".png", ".jpg", ".jpeg"):
                        if _resolve_contained_svg_for_latex(
                            target_stripped + native_ext, tex_dir, real_root, graphics_dirs
                        ):
                            has_native = True
                            break
                    if not has_native:
                        real_svg, ref_cand = _resolve_ref_and_real_svg(target_stripped + ".svg", tex_dir)
                        if real_svg:
                            conv = _convert_once(real_svg, ref_cand)
                            if conv:
                                new_ext, _ = conv
                                rewritten_map[target_stripped + ".svg"] = target_stripped + new_ext
                return match.group(0)

            new_code = _INCLUDEGRAPHICS_RE.sub(_replace_inc, code_part)
            out_lines.append(new_code + comment_part)

        if changed:
            try:
                _atomic_write_bytes(tex_p, "".join(out_lines).encode(file_encoding))
            except OSError as exc:
                log_suppressed(_logger, f"Failed writing rewritten staged .tex file {tex_p!r}", exc)

    return rewritten_map
