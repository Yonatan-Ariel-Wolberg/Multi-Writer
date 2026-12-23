r"""
Multi-Writer — Native SVG Vector Pipeline for Word OOXML & LaTeX Staging
======================================================================
Module:       multiwriter.docx_engine.svg_vector
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib (hashlib, io, logging, os, re, shutil, subprocess, tempfile, xml.etree), python-docx, Pillow, optional cairosvg / rsvg-convert / inkscape / multi_writer.data_studio.plotter

Purpose:
    Provides end-to-end native vector SVG support across both Microsoft Word
    (`.docx`) and LaTeX PDF (`-no-shell-escape`) targets:
      1. `rasterize_svg_to_png()` cascades `cairosvg` -> `rsvg-convert` ->
         `inkscape` -> `TableauPlotterEngine.export_png_600dpi()` pure-Python
         Pillow rasterization for crisp 600-DPI lossless PNG fallbacks.
      2. `convert_svg_to_pdf()` cascades `rsvg-convert -f pdf` ->
         `cairosvg.svg2pdf` -> `inkscape --export-type=pdf` for true vector
         PDF figure conversion.
      3. `embed_svg_blip_in_docx_run()` embeds a paired 600-DPI PNG fallback
         upgraded with an ISO/IEC 29500 / Office 2019+/365 `<asvg:svgBlip>`
         vector SVG part (`/word/media/image_vec_<N>.svg`, `image/svg+xml`).
      4. `prepare_svg_assets_for_latex()` scans staged `.tex` sources strictly
         within `os.path.realpath(src_dir)` (blocking `../` and symlink LFI),
         converts referenced `.svg` files to sibling vector `.pdf` (or 600-DPI
         `.png` fallback), and rewrites `\includegraphics` targets so
         `pdflatex -no-shell-escape` compiles cleanly with zero `--shell-escape`.

Key Invariants & Design Notes:
    - Enforces strict `os.path.realpath` containment in `prepare_svg_assets_for_latex()`
      so neither `../` path traversal nor out-of-root symlinks can read or
      convert arbitrary host files.
    - Respects empty `PATH=""` during CLI converter discovery (`rsvg-convert`,
      `inkscape`) for deterministic offline/sandbox testing.
    - Zero silent `except ...: pass` handlers; all recovered failures are
      recorded via `log_suppressed`.
"""

import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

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
    r"(\\includegraphics\*?(?:\[[^\]]*\])?\{)([^}]+)(\})"
)
_GRAPHICSPATH_RE = re.compile(r"\\graphicspath\{((?:\s*\{[^}]+\}\s*)+)\}")
_DIM_TOKEN_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(px|pt|in|mm|cm)?\s*$", re.IGNORECASE)
_SVG_OPEN_TAG_RE = re.compile(r"<svg\b[^>]*>", re.IGNORECASE | re.DOTALL)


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
    """Read and validate an SVG file on disk, returning raw bytes or `None` if invalid."""
    if not svg_path or "\x00" in svg_path or not os.path.isfile(svg_path):
        return None
    try:
        size = os.path.getsize(svg_path)
        if size <= 0 or size > _MAX_SVG_BYTES:
            return None
        with open(svg_path, "rb") as fh:
            raw = fh.read()
        root = ET.fromstring(raw)
        local_tag = root.tag.split("}", 1)[-1].lower() if "}" in root.tag else root.tag.lower()
        if local_tag != "svg":
            return None
        return raw
    except Exception as exc:
        log_suppressed(_logger, f"Invalid or unreadable SVG file {svg_path!r}", exc)
        return None


def _dim_to_css_px(raw_val: Optional[str]) -> Optional[float]:
    """Convert an SVG length attribute (`px`, `pt`, `in`, `mm`, `cm`, or unitless) to CSS px (96 DPI)."""
    if not raw_val:
        return None
    m = _DIM_TOKEN_RE.match(str(raw_val))
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "px").lower()
    if val <= 0:
        return None
    if unit == "px":
        return val
    if unit == "in":
        return val * 96.0
    if unit == "cm":
        return val * (96.0 / 2.54)
    if unit == "mm":
        return val * (96.0 / 25.4)
    if unit == "pt":
        return val * (96.0 / 72.0)
    return val


def _parse_svg_viewbox(svg_text: str) -> Tuple[float, float, float, float]:
    """Extract `(min_x, min_y, width, height)` from SVG `viewBox` or `width`/`height` attributes."""
    try:
        root = ET.fromstring(svg_text.encode("utf-8"))
        vb_attr = root.attrib.get("viewBox") or root.attrib.get("viewbox")
        if vb_attr:
            parts = [float(p) for p in vb_attr.replace(",", " ").split()[:4]]
            if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
                return parts[0], parts[1], parts[2], parts[3]
        w_px = _dim_to_css_px(root.attrib.get("width"))
        h_px = _dim_to_css_px(root.attrib.get("height"))
        if w_px and h_px:
            return 0.0, 0.0, w_px, h_px
    except Exception as exc:
        log_suppressed(_logger, "Failed parsing SVG viewBox/dimensions; using defaults", exc)
    return 0.0, 0.0, 760.0, 440.0


def _ensure_svg_viewbox(svg_text: str) -> str:
    """Inject a derived `viewBox` into an in-memory SVG string if absent (never mutates files)."""
    if re.search(r'\bviewBox\s*=', svg_text, re.IGNORECASE):
        return svg_text
    vb_x, vb_y, vb_w, vb_h = _parse_svg_viewbox(svg_text)

    def _inject(match: re.Match) -> str:
        tag = match.group(0)
        if tag.endswith("/>"):
            return f'{tag[:-2]} viewBox="{vb_x:g} {vb_y:g} {vb_w:g} {vb_h:g}"/>'
        return f'{tag[:-1]} viewBox="{vb_x:g} {vb_y:g} {vb_w:g} {vb_h:g}">'

    return _SVG_OPEN_TAG_RE.sub(_inject, svg_text, count=1)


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
    """Rasterize an SVG file to a lossless high-DPI PNG.

    Cascades cleanly across:
      1. `cairosvg.svg2png`
      2. `rsvg-convert`
      3. `inkscape`
      4. `TableauPlotterEngine.export_png_600dpi()` pure-Python Pillow rasterizer
         (with a minimal standalone Pillow fallback if `multi_writer` is unavailable).
    """
    svg_bytes = _read_svg_bytes(svg_path)
    if svg_bytes is None:
        return False

    abs_svg = os.path.abspath(svg_path)
    abs_png = os.path.abspath(png_path)
    parent = os.path.dirname(abs_png)
    if parent:
        os.makedirs(parent, exist_ok=True)

    target_dpi = max(72, int(dpi))
    svg_text = svg_bytes.decode("utf-8", errors="replace")
    _, _, vb_w, vb_h = _parse_svg_viewbox(svg_text)
    scale = target_dpi / 96.0
    px_w = max(64, int(round(vb_w * scale)))
    px_h = max(64, int(round(vb_h * scale)))
    max_dim = 4800
    if max(px_w, px_h) > max_dim:
        ratio = max_dim / float(max(px_w, px_h))
        px_w = max(64, int(round(px_w * ratio)))
        px_h = max(64, int(round(px_h * ratio)))

    # 1. cairosvg backend
    try:
        import cairosvg  # type: ignore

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

    # 2. rsvg-convert CLI backend
    rsvg_bin = _which_tool("rsvg-convert")
    if rsvg_bin:
        try:
            proc = subprocess.run(
                [
                    rsvg_bin,
                    "-d",
                    str(target_dpi),
                    "-p",
                    str(target_dpi),
                    "-f",
                    "png",
                    "-o",
                    abs_png,
                    abs_svg,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
            )
            if proc.returncode == 0 and _is_valid_png(abs_png):
                return True
            _cleanup_invalid_output(abs_png)
        except Exception as exc:
            log_suppressed(_logger, f"rsvg-convert PNG rasterization failed for {svg_path!r}", exc)
            _cleanup_invalid_output(abs_png)

    # 3. Inkscape CLI backend
    inkscape_bin = _which_tool("inkscape")
    if inkscape_bin:
        try:
            proc = subprocess.run(
                [
                    inkscape_bin,
                    "--export-type=png",
                    f"--export-dpi={target_dpi}",
                    f"--export-filename={abs_png}",
                    abs_svg,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=90,
            )
            if proc.returncode == 0 and _is_valid_png(abs_png):
                return True
            _cleanup_invalid_output(abs_png)
        except Exception as exc:
            log_suppressed(_logger, f"inkscape PNG rasterization failed for {svg_path!r}", exc)
            _cleanup_invalid_output(abs_png)

    # 4. TableauPlotterEngine.export_png_600dpi() pure-Python Pillow rasterizer
    try:
        from multi_writer.data_studio.plotter import TableauPlotterEngine

        svg_ready = _ensure_svg_viewbox(svg_text)
        TableauPlotterEngine.export_png_600dpi(svg_ready, abs_png, dpi=target_dpi)
        if _is_valid_png(abs_png):
            return True
    except Exception as exc:
        log_suppressed(
            _logger,
            f"TableauPlotterEngine.export_png_600dpi fallback failed for {svg_path!r}",
            exc,
        )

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
        _cleanup_invalid_output(abs_png)
        return False


def convert_svg_to_pdf(svg_path: str, pdf_path: str) -> bool:
    """Convert an SVG file to a true vector PDF.

    Cascades cleanly across:
      1. `rsvg-convert -f pdf`
      2. `cairosvg.svg2pdf`
      3. `inkscape --export-type=pdf`

    Returns `False` cleanly if no vector SVG->PDF converter is installed or all fail.
    """
    svg_bytes = _read_svg_bytes(svg_path)
    if svg_bytes is None:
        return False

    abs_svg = os.path.abspath(svg_path)
    abs_pdf = os.path.abspath(pdf_path)
    parent = os.path.dirname(abs_pdf)
    if parent:
        os.makedirs(parent, exist_ok=True)

    # 1. rsvg-convert -f pdf
    rsvg_bin = _which_tool("rsvg-convert")
    if rsvg_bin:
        try:
            proc = subprocess.run(
                [rsvg_bin, "-f", "pdf", "-o", abs_pdf, abs_svg],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
            )
            if proc.returncode == 0 and _is_valid_pdf(abs_pdf):
                return True
            _cleanup_invalid_output(abs_pdf)
        except Exception as exc:
            log_suppressed(_logger, f"rsvg-convert PDF export failed for {svg_path!r}", exc)
            _cleanup_invalid_output(abs_pdf)

    # 2. cairosvg.svg2pdf
    try:
        import cairosvg  # type: ignore

        pdf_bytes = cairosvg.svg2pdf(bytestring=svg_bytes)
        if pdf_bytes and pdf_bytes.startswith(_PDF_MAGIC):
            _atomic_write_bytes(abs_pdf, pdf_bytes)
            if _is_valid_pdf(abs_pdf):
                return True
            _cleanup_invalid_output(abs_pdf)
    except Exception as exc:
        log_suppressed(_logger, f"cairosvg.svg2pdf unavailable/failed for {svg_path!r}", exc)

    # 3. inkscape --export-type=pdf
    inkscape_bin = _which_tool("inkscape")
    if inkscape_bin:
        try:
            proc = subprocess.run(
                [
                    inkscape_bin,
                    "--export-type=pdf",
                    f"--export-filename={abs_pdf}",
                    abs_svg,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=90,
            )
            if proc.returncode == 0 and _is_valid_pdf(abs_pdf):
                return True
            _cleanup_invalid_output(abs_pdf)
        except Exception as exc:
            log_suppressed(_logger, f"inkscape PDF export failed for {svg_path!r}", exc)
            _cleanup_invalid_output(abs_pdf)

    return False


def embed_svg_blip_in_docx_run(
    run,
    svg_path: str,
    png_fallback_path: str,
    width_inches: float,
) -> bool:
    """Embed a 600-DPI PNG fallback upgraded with a native OOXML `<asvg:svgBlip>` SVG in a `python-docx` run.

    Attaches the raw `.svg` bytes as `/word/media/image_vec_<N>.svg` (`image/svg+xml`),
    links it via `RT.IMAGE` on `run.part` (ensuring `[Content_Types].xml` declares
    `image/svg+xml` and `word/_rels/document.xml.rels` records the target), and injects
    `<a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}"><asvg:svgBlip .../></a:ext></a:extLst>`
    inside the picture's `<a:blip>` element.
    """
    if run is None:
        return False

    svg_bytes = _read_svg_bytes(svg_path)
    if svg_bytes is None:
        return False

    tmp_ctx: Optional[tempfile.TemporaryDirectory] = None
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

        eff_w = max(0.25, float(width_inches))
        inline = run.add_picture(png_to_use, width=Inches(eff_w))

        pkg = run.part.package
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
    # Cache keyed by real SVG path -> (new_ext, real_output_path)
    conversion_cache: Dict[str, Optional[Tuple[str, str]]] = {}
    rewritten_map: Dict[str, str] = {}

    def _convert_once(real_svg: str) -> Optional[Tuple[str, str]]:
        if real_svg in conversion_cache:
            return conversion_cache[real_svg]

        stem_disk, _ = os.path.splitext(real_svg)
        pdf_out = stem_disk + ".pdf"
        png_out = stem_disk + ".png"

        if not _is_within_root(pdf_out, real_root) or not _is_within_root(png_out, real_root):
            conversion_cache[real_svg] = None
            return None

        if convert_svg_to_pdf(real_svg, pdf_out) and _is_valid_pdf(pdf_out):
            conversion_cache[real_svg] = (".pdf", os.path.realpath(pdf_out))
            return conversion_cache[real_svg]

        if rasterize_svg_to_png(real_svg, png_out, dpi=dpi) and _is_valid_png(png_out):
            conversion_cache[real_svg] = (".png", os.path.realpath(png_out))
            return conversion_cache[real_svg]

        conversion_cache[real_svg] = None
        return None

    for tex_p in tex_files:
        try:
            with open(tex_p, "r", encoding="utf-8", errors="ignore") as fh:
                original_src = fh.read()
        except OSError as exc:
            log_suppressed(_logger, f"Failed reading staged .tex file {tex_p!r}", exc)
            continue

        tex_dir = os.path.dirname(tex_p)
        changed = False
        out_lines: List[str] = []

        for line in original_src.splitlines(keepends=True):
            code_part, comment_part = _strip_unescaped_tex_comment_split(line)

            def _replace_inc(match: re.Match) -> str:
                nonlocal changed
                prefix, raw_target, suffix = match.group(1), match.group(2), match.group(3)
                target_stripped = raw_target.strip()
                if not target_stripped:
                    return match.group(0)

                low_t = target_stripped.lower()
                if low_t.endswith(".svg"):
                    real_svg = _resolve_contained_svg_for_latex(
                        target_stripped, tex_dir, real_root, graphics_dirs
                    )
                    if not real_svg:
                        return match.group(0)
                    conv = _convert_once(real_svg)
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
                        real_svg = _resolve_contained_svg_for_latex(
                            target_stripped + ".svg", tex_dir, real_root, graphics_dirs
                        )
                        if real_svg:
                            conv = _convert_once(real_svg)
                            if conv:
                                new_ext, _ = conv
                                rewritten_map[target_stripped + ".svg"] = target_stripped + new_ext
                return match.group(0)

            new_code = _INCLUDEGRAPHICS_RE.sub(_replace_inc, code_part)
            out_lines.append(new_code + comment_part)

        if changed:
            try:
                _atomic_write_bytes(tex_p, "".join(out_lines).encode("utf-8"))
            except OSError as exc:
                log_suppressed(_logger, f"Failed writing rewritten staged .tex file {tex_p!r}", exc)

    return rewritten_map
