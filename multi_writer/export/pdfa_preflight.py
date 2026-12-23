"""
Multi-Writer — Archival PDF/A-2b, Print-Shop Cover & Visual Preflight Engine
======================================================================
Module:       multi_writer.export.pdfa_preflight
Layer:        Exporters
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (math, os, re, shutil, subprocess, tempfile, typing);
              pypdf (BSD-3-Clause); optional local Ghostscript CLI (`gs`)

Purpose:
    Provides offline archival and print-production verification workflows:
      1. ``convert_to_pdfa2b()``: Invokes local Ghostscript (``gs``) with
         ``-dPDFA=2 -dBATCH -dNOPAUSE -dNOOUTERSAVE
         -sColorConversionStrategy=UseDeviceIndependentColor -sDEVICE=pdfwrite
         -dPDFACompatibilityPolicy=1 -dSAFER`` and atomic temp-file +
         ``os.replace`` output, returning structured status (and graceful
         guidance when ``gs`` is absent).
      2. ``calculate_paperback_cover_specs()``: Exact KDP / IngramSpark
         paperback cover spine, trim box, bleed box, safe zone, and
         ``spine_text_allowed`` (``page_count >= 79``) calculations across
         ``white``, ``cream``, ``color``, and ``standard_color`` paper stocks.
      3. ``run_pdf_visual_preflight()``: Read-only ``pypdf`` audit inspecting
         page count & size consistency, ``/Type3`` bitmap fonts, effective
         rendered font sizes parsed from content-stream ``Tf`` operators with
         CTM/Tm matrix scaling (flagging ``< min_font_pt``), embedded raster
         image pixel dimensions & estimated effective DPI (flagging
         ``< min_image_dpi``), and blank/near-empty pages.

Key Invariants & Design Notes:
    - Strictly read-only on input PDFs; ``convert_to_pdfa2b`` always writes
      atomically via sibling temporary file + ``os.replace``.
    - PostScript pdfmark titles are strictly escaped so arbitrary user strings
      cannot inject PostScript operators.
    - Zero silent ``except ...: pass`` handlers and zero external network calls.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("export.pdfa_preflight")

_PDF_MAGIC = b"%PDF-"
_MM_PER_INCH = 25.4
_PT_PER_INCH = 72.0

# Exact KDP / IngramSpark paperback page calipers (inches per page)
PAPER_STOCK_CALIPER_IN: Dict[str, float] = {
    "white": 0.002252,
    "cream": 0.0025,
    "color": 0.002347,
    "standard_color": 0.002252,
}

SPINE_TEXT_MIN_PAGES = 79
SPINE_TEXT_SAFE_MARGIN_IN = 0.0625

# Common print/thesis page dimensions in PostScript points (width, height)
_STANDARD_PAGE_SIZES_PT: Tuple[Tuple[str, float, float], ...] = (
    ("A4", 595.28, 841.89),
    ("Letter", 612.0, 792.0),
    ("Legal", 612.0, 1008.0),
    ("A5", 419.53, 595.28),
    ("6x9 Trade", 432.0, 648.0),
    ("B5", 498.90, 708.66),
)

_PAINT_OPERATORS = frozenset({b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"sh"})
_TEXT_SHOW_OPERATORS = frozenset({b"Tj", b"TJ", b"'", b'"'})


# =============================================================================
# 1. Archival PDF/A-2b Conversion (Local Ghostscript)
# =============================================================================

def detect_ghostscript() -> Optional[str]:
    """Locate local Ghostscript CLI binary (`gs` / `gswin64c` / `gswin32c`)."""
    path_env = os.environ.get("PATH", "")
    if path_env:
        for name in ("gs", "gswin64c", "gswin32c"):
            found = shutil.which(name, path=path_env)
            if found:
                return found
    for candidate in ("/usr/bin/gs", "/usr/local/bin/gs", "/opt/homebrew/bin/gs"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _sanitize_pdfa_docinfo_title(text: str) -> str:
    """
    Sanitize a title string for Ghostscript PDF/A-2b ``/DOCINFO pdfmark``.

    Ghostscript 9.5x rejects backslash-escaped characters and non-ASCII bytes
    inside ``/DOCINFO`` when synthesizing PDF/A XMP metadata, silently discarding
    the entire ``DOCINFO`` block. Normalizing ``(``/``)``/``\\`` and non-ASCII
    glyphs guarantees both zero PostScript injection and reliable XMP preservation.
    """
    out: List[str] = []
    for ch in str(text or ""):
        code = ord(ch)
        if code < 32 or code == 127:
            out.append(" ")
        elif ch == "(":
            out.append("[")
        elif ch == ")":
            out.append("]")
        elif ch == "\\":
            out.append("/")
        elif code < 127:
            out.append(ch)
        else:
            out.append("-")
    return " ".join("".join(out).split())


def _is_valid_pdf_file(path: str) -> bool:
    try:
        if not path or not os.path.isfile(path) or os.path.getsize(path) < 64:
            return False
        with open(path, "rb") as fh:
            head = fh.read(1024)
            return _PDF_MAGIC in head
    except OSError as exc:
        log_suppressed(_logger, f"Failed inspecting PDF header for {path!r}", exc)
        return False


def _validate_pdf_structure(path: str) -> Tuple[bool, int, str]:
    """Validate structural readability & non-encryption of a PDF file via pypdf before/after conversion."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return True, -1, ""
    try:
        reader = PdfReader(path)
        if getattr(reader, "is_encrypted", False):
            dec_ok = False
            try:
                dec_ok = bool(reader.decrypt(""))
            except Exception as dec_exc:
                log_suppressed(_logger, f"Failed empty-password decrypt check on {path!r}", dec_exc)
                dec_ok = False
            if not dec_ok:
                return False, 0, "PDF is encrypted and cannot be converted without decryption."
        pages = list(reader.pages)
        if len(pages) < 1:
            return False, 0, "PDF contains 0 readable pages."
        # Touch first page mediabox to confirm page tree integrity
        _ = pages[0].mediabox
        return True, len(pages), ""
    except Exception as exc:
        return False, 0, f"Corrupt or unreadable PDF structure: {exc}"


def convert_to_pdfa2b(
    input_pdf: str,
    output_pdf: str,
    title: str = "",
    timeout_sec: int = 120,
) -> Dict[str, Any]:
    """
    Convert an existing PDF to archival ISO 19005-2 PDF/A-2b via local Ghostscript.

    Validates input PDF structure before Ghostscript (preventing false-PASS on corrupt
    garbage files), verifies output page count & integrity before atomic ``os.replace``,
    and catches filesystem errors cleanly.
    """
    abs_in = os.path.abspath(str(input_pdf or ""))
    abs_out = os.path.abspath(str(output_pdf or ""))

    if not input_pdf or "\x00" in str(input_pdf) or not _is_valid_pdf_file(abs_in):
        return {
            "ok": False,
            "output_pdf": abs_out,
            "pdfa_part": "2b",
            "size_bytes": 0,
            "error": f"Input PDF does not exist or is not a valid PDF file: {input_pdf!r}",
        }

    in_valid, in_pages, in_err = _validate_pdf_structure(abs_in)
    if not in_valid:
        return {
            "ok": False,
            "output_pdf": abs_out,
            "pdfa_part": "2b",
            "size_bytes": 0,
            "error": f"Invalid input PDF rejected before conversion: {in_err}",
        }

    if not output_pdf or "\x00" in str(output_pdf):
        return {
            "ok": False,
            "output_pdf": abs_out,
            "pdfa_part": "2b",
            "size_bytes": 0,
            "error": "Output PDF path is invalid.",
        }

    gs_bin = detect_ghostscript()
    if not gs_bin:
        return {
            "ok": False,
            "output_pdf": abs_out,
            "pdfa_part": "2b",
            "size_bytes": 0,
            "error": (
                "Ghostscript ('gs') was not found on PATH. Install Ghostscript "
                "(e.g., `apt install ghostscript`, `dnf install ghostscript`, or "
                "`brew install ghostscript`) to enable offline PDF/A-2b archival conversion."
            ),
        }

    tmp_out: Optional[str] = None
    tmp_pdfmark: Optional[str] = None
    try:
        out_dir = os.path.dirname(abs_out)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        fd_out, tmp_out = tempfile.mkstemp(prefix=".mw_pdfa_", suffix=".pdf", dir=out_dir or None)
        os.close(fd_out)

        cmd: List[str] = [
            gs_bin,
            "-dPDFA=2",
            "-dBATCH",
            "-dNOPAUSE",
            "-dNOOUTERSAVE",
            "-sColorConversionStrategy=UseDeviceIndependentColor",
            "-sDEVICE=pdfwrite",
            "-dPDFACompatibilityPolicy=1",
            "-dSAFER",
            f"-sOutputFile={tmp_out}",
        ]

        clean_title = _sanitize_pdfa_docinfo_title(str(title or ""))
        if clean_title:
            fd_pm, tmp_pdfmark = tempfile.mkstemp(prefix=".mw_pdfmark_", suffix=".ps", dir=out_dir or None)
            with os.fdopen(fd_pm, "w", encoding="ascii") as pm_fh:
                pm_fh.write(f"[ /Title ({clean_title}) /DOCINFO pdfmark\n")
            cmd.append(tmp_pdfmark)

        cmd.append(abs_in)

        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=max(5, int(timeout_sec)),
        )

        if proc.returncode != 0 or not _is_valid_pdf_file(tmp_out):
            err_detail = (proc.stderr or proc.stdout or "").strip()
            return {
                "ok": False,
                "output_pdf": abs_out,
                "pdfa_part": "2b",
                "size_bytes": 0,
                "error": f"Ghostscript PDF/A-2b conversion failed (rc={proc.returncode}): {err_detail[:400]}",
            }

        out_valid, out_pages, out_err = _validate_pdf_structure(tmp_out)
        if not out_valid or (in_pages > 0 and out_pages != in_pages):
            return {
                "ok": False,
                "output_pdf": abs_out,
                "pdfa_part": "2b",
                "size_bytes": 0,
                "error": (
                    f"Ghostscript output PDF failed post-conversion verification "
                    f"(in_pages={in_pages}, out_pages={out_pages}): {out_err}"
                ),
            }

        os.replace(tmp_out, abs_out)
        tmp_out = None  # Ownership transferred to abs_out
        size_bytes = os.path.getsize(abs_out)
        return {
            "ok": True,
            "output_pdf": abs_out,
            "pdfa_part": "2b",
            "size_bytes": size_bytes,
            "error": "",
            "ghostscript_path": gs_bin,
        }
    except subprocess.TimeoutExpired as exc:
        log_suppressed(_logger, f"Ghostscript PDF/A-2b timed out after {timeout_sec}s", exc)
        return {
            "ok": False,
            "output_pdf": abs_out,
            "pdfa_part": "2b",
            "size_bytes": 0,
            "error": f"Ghostscript PDF/A-2b conversion timed out after {timeout_sec}s.",
        }
    except Exception as exc:
        log_suppressed(_logger, f"Ghostscript PDF/A-2b error for {abs_in!r}", exc)
        return {
            "ok": False,
            "output_pdf": abs_out,
            "pdfa_part": "2b",
            "size_bytes": 0,
            "error": f"PDF/A-2b conversion error: {exc}",
        }
    finally:
        for leftover in (tmp_out, tmp_pdfmark):
            if leftover and os.path.exists(leftover):
                try:
                    os.unlink(leftover)
                except OSError as rm_exc:
                    log_suppressed(_logger, f"Failed removing temporary PDF/A file {leftover!r}", rm_exc)


# =============================================================================
# 2. KDP / IngramSpark Paperback Print-Shop Cover Calculator
# =============================================================================

def calculate_paperback_cover_specs(
    page_count: int,
    paper_stock: str = "white",
    trim_in: Tuple[float, float] = (6.0, 9.0),
    bleed_in: float = 0.125,
    safe_margin_in: float = 0.25,
) -> Dict[str, Any]:
    """
    Calculate exact KDP / IngramSpark paperback cover geometry, spine width,
    trim box, bleed box, safe zones, and spine-text eligibility.

    Industry page calipers:
      - ``white``:          ``0.002252`` in/page
      - ``cream``:          ``0.0025`` in/page
      - ``color``:          ``0.002347`` in/page
      - ``standard_color``: ``0.002252`` in/page
    """
    if isinstance(page_count, bool) or isinstance(page_count, float):
        raise ValueError(f"page_count must be a positive integer, got {page_count!r}")
    pages = int(page_count)
    if pages < 1:
        raise ValueError(f"page_count must be >= 1, got {page_count!r}")

    stock = str(paper_stock or "white").strip().lower()
    if stock not in PAPER_STOCK_CALIPER_IN:
        raise ValueError(
            f"Unsupported paper_stock {paper_stock!r}. "
            f"Expected one of {tuple(PAPER_STOCK_CALIPER_IN.keys())}."
        )

    if not isinstance(trim_in, (tuple, list)) or len(trim_in) != 2:
        raise ValueError("trim_in must be a (width_in, height_in) 2-tuple.")
    trim_w = float(trim_in[0])
    trim_h = float(trim_in[1])
    if not (math.isfinite(trim_w) and math.isfinite(trim_h)) or trim_w <= 0 or trim_h <= 0:
        raise ValueError(f"trim_in dimensions must be finite positive numbers, got {trim_in!r}")

    bleed = float(bleed_in)
    safe = float(safe_margin_in)
    if not (math.isfinite(bleed) and math.isfinite(safe)) or bleed < 0 or safe < 0:
        raise ValueError("bleed_in and safe_margin_in must be finite non-negative numbers.")

    caliper = PAPER_STOCK_CALIPER_IN[stock]
    spine_width_in = pages * caliper
    spine_width_mm = spine_width_in * _MM_PER_INCH

    full_cover_width_in = (2.0 * trim_w) + spine_width_in + (2.0 * bleed)
    full_cover_height_in = trim_h + (2.0 * bleed)
    spine_text_allowed = pages >= SPINE_TEXT_MIN_PAGES

    trim_box_in = {
        "x": round(bleed, 6),
        "y": round(bleed, 6),
        "width": round((2.0 * trim_w) + spine_width_in, 6),
        "height": round(trim_h, 6),
    }
    bleed_box_in = {
        "x": 0.0,
        "y": 0.0,
        "width": round(full_cover_width_in, 6),
        "height": round(full_cover_height_in, 6),
    }
    safe_zone_in = {
        "back_cover": {
            "x": round(bleed + safe, 6),
            "y": round(bleed + safe, 6),
            "width": round(max(0.0, trim_w - 2.0 * safe), 6),
            "height": round(max(0.0, trim_h - 2.0 * safe), 6),
        },
        "front_cover": {
            "x": round(bleed + trim_w + spine_width_in + safe, 6),
            "y": round(bleed + safe, 6),
            "width": round(max(0.0, trim_w - 2.0 * safe), 6),
            "height": round(max(0.0, trim_h - 2.0 * safe), 6),
        },
        "spine": {
            "x": round(bleed + trim_w, 6),
            "y": round(bleed + safe, 6),
            "width": round(spine_width_in, 6),
            "height": round(max(0.0, trim_h - 2.0 * safe), 6),
            "text_safe_margin_in": SPINE_TEXT_SAFE_MARGIN_IN,
            "max_text_width_in": round(max(0.0, spine_width_in - 2.0 * SPINE_TEXT_SAFE_MARGIN_IN), 6),
        },
    }

    warnings: List[str] = []
    if not spine_text_allowed:
        warnings.append(
            f"Spine text is prohibited below {SPINE_TEXT_MIN_PAGES} pages "
            f"(current page_count={pages}, spine={spine_width_in:.4f} in)."
        )
    if pages < 24:
        warnings.append(
            f"Page count ({pages}) is below the standard 24-page KDP/IngramSpark paperback minimum."
        )

    return {
        "page_count": pages,
        "paper_stock": stock,
        "caliper_in_per_page": caliper,
        "trim_in": (trim_w, trim_h),
        "bleed_in": bleed,
        "safe_margin_in": safe,
        "spine_width_in": round(spine_width_in, 6),
        "spine_width_mm": round(spine_width_mm, 4),
        "full_cover_width_in": round(full_cover_width_in, 6),
        "full_cover_height_in": round(full_cover_height_in, 6),
        "full_cover_width_mm": round(full_cover_width_in * _MM_PER_INCH, 4),
        "full_cover_height_mm": round(full_cover_height_in * _MM_PER_INCH, 4),
        "trim_box_in": trim_box_in,
        "bleed_box_in": bleed_box_in,
        "safe_zone_in": safe_zone_in,
        "spine_text_allowed": spine_text_allowed,
        "warnings": warnings,
    }


# =============================================================================
# 3. Read-Only Rendered-PDF Visual Preflight (pypdf)
# =============================================================================

_Matrix6 = Tuple[float, float, float, float, float, float]
_IDENTITY: _Matrix6 = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _matmul_2d(m1: _Matrix6, m2: _Matrix6) -> _Matrix6:
    """Multiply two 2D affine PDF matrices ``m1 * m2`` in row-vector convention."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _as_float(obj: Any, default: float = 0.0) -> float:
    try:
        val = float(obj)
        return val if math.isfinite(val) else default
    except (TypeError, ValueError):
        return default


def _deref(obj: Any) -> Any:
    if hasattr(obj, "get_object"):
        try:
            return obj.get_object()
        except Exception as exc:
            log_suppressed(_logger, "Failed dereferencing PDF indirect object", exc)
    return obj


def _classify_page_size(width_pt: float, height_pt: float, tol_pt: float = 4.0) -> str:
    w, h = min(width_pt, height_pt), max(width_pt, height_pt)
    orientation = "Portrait" if height_pt >= width_pt else "Landscape"
    for label, sw, sh in _STANDARD_PAGE_SIZES_PT:
        if abs(w - sw) <= tol_pt and abs(h - sh) <= tol_pt:
            return f"{label} ({orientation})"
    return f"Custom {width_pt * _MM_PER_INCH / _PT_PER_INCH:.1f}x{height_pt * _MM_PER_INCH / _PT_PER_INCH:.1f}mm ({orientation})"


def _has_visible_text_operand(operands: Sequence[Any], op: bytes) -> bool:
    """Return True if a PDF text-showing operator renders at least one non-whitespace character."""
    if not operands:
        return False
    if op == b"TJ":
        arr = operands[0]
        try:
            parts: List[str] = []
            for item in arr:
                if isinstance(item, bytes):
                    parts.append(item.decode("latin-1", errors="ignore"))
                elif isinstance(item, str):
                    parts.append(item)
            return bool("".join(parts).strip())
        except TypeError:
            return True
    target = operands[-1]
    if isinstance(target, bytes):
        return bool(target.decode("latin-1", errors="ignore").strip())
    if isinstance(target, str):
        return bool(target.strip())
    return True


def _inspect_resources_fonts_and_xobjects(
    resources: Any,
    page_num: int,
    type3_out: List[Dict[str, Any]],
    image_meta_map: Dict[str, Dict[str, Any]],
    form_xobj_map: Dict[str, Any],
    visited_ids: Set[int],
) -> None:
    res = _deref(resources)
    if not res or not hasattr(res, "get"):
        return

    fonts = _deref(res.get("/Font"))
    if fonts and hasattr(fonts, "items"):
        for fname, fref in fonts.items():
            fobj = _deref(fref)
            if not fobj or not hasattr(fobj, "get"):
                continue
            subtype = str(fobj.get("/Subtype", ""))
            if subtype == "/Type3":
                base_font = str(fobj.get("/BaseFont", fobj.get("/Name", fname)))
                type3_out.append(
                    {
                        "page": page_num,
                        "font_key": str(fname),
                        "base_font": base_font,
                        "subtype": subtype,
                    }
                )

    xobjs = _deref(res.get("/XObject"))
    if xobjs and hasattr(xobjs, "items"):
        for xname, xref in xobjs.items():
            xobj = _deref(xref)
            if not xobj or not hasattr(xobj, "get"):
                continue
            obj_ident = id(xobj)
            subtype = str(xobj.get("/Subtype", ""))
            key = str(xname)
            if subtype == "/Image":
                px_w = int(_as_float(xobj.get("/Width"), 0))
                px_h = int(_as_float(xobj.get("/Height"), 0))
                image_meta_map[key] = {
                    "page": page_num,
                    "name": key,
                    "width_px": px_w,
                    "height_px": px_h,
                    "color_space": str(_deref(xobj.get("/ColorSpace", ""))),
                }
            elif subtype == "/Form":
                form_xobj_map[key] = xobj
                if obj_ident not in visited_ids:
                    visited_ids.add(obj_ident)
                    sub_res = xobj.get("/Resources")
                    if sub_res is not None:
                        # Audit Type-3 fonts inside Form XObjects without clobbering page-level image_meta_map!
                        _inspect_resources_fonts_and_xobjects(
                            sub_res, page_num, type3_out, {}, {}, visited_ids
                        )


def _walk_content_stream(
    stream_obj: Any,
    reader: Any,
    page_num: int,
    init_ctm: _Matrix6,
    image_meta_map: Dict[str, Dict[str, Any]],
    form_xobj_map: Dict[str, Any],
    min_font_pt: float,
    tiny_fonts_out: List[Dict[str, Any]],
    placed_images_out: List[Dict[str, Any]],
    stats: Dict[str, int],
    depth: int = 0,
) -> None:
    if stream_obj is None or depth > 6:
        return
    from pypdf.generic import ContentStream

    try:
        cs = ContentStream(stream_obj, reader)
        ops = cs.operations
    except Exception as exc:
        log_suppressed(_logger, f"Failed parsing content stream on page {page_num}", exc)
        stats["stream_errors"] = stats.get("stream_errors", 0) + 1
        return

    # Stack full graphics-state tuple (ctm, font_name, font_tf_size, tz_scale) on q/Q
    gstate_stack: List[Tuple[_Matrix6, str, Optional[float], float]] = []
    ctm: _Matrix6 = init_ctm
    tm: _Matrix6 = _IDENTITY
    current_font_name = ""
    current_tf_size: Optional[float] = None
    tz_scale: float = 100.0
    in_text = False
    drawn_since_tf = False
    recorded_tiny_on_tf = False

    def _record_tiny_if_needed(eff_pt: float) -> None:
        nonlocal recorded_tiny_on_tf
        if 0.01 < eff_pt < min_font_pt and not recorded_tiny_on_tf:
            recorded_tiny_on_tf = True
            tiny_fonts_out.append(
                {
                    "page": page_num,
                    "font": current_font_name or "unknown",
                    "raw_tf_pt": round(current_tf_size or 0.0, 3),
                    "effective_pt": round(eff_pt, 3),
                }
            )

    for operands, operator in ops:
        op = operator if isinstance(operator, bytes) else str(operator).encode("latin-1", errors="ignore")

        if op == b"q":
            gstate_stack.append((ctm, current_font_name, current_tf_size, tz_scale))
        elif op == b"Q":
            if gstate_stack:
                ctm, current_font_name, current_tf_size, tz_scale = gstate_stack.pop()
            else:
                ctm = init_ctm
            recorded_tiny_on_tf = False
        elif op == b"cm" and len(operands) >= 6:
            mat: _Matrix6 = (
                _as_float(operands[0], 1.0),
                _as_float(operands[1], 0.0),
                _as_float(operands[2], 0.0),
                _as_float(operands[3], 1.0),
                _as_float(operands[4], 0.0),
                _as_float(operands[5], 0.0),
            )
            ctm = _matmul_2d(mat, ctm)
            recorded_tiny_on_tf = False
        elif op == b"Tz" and len(operands) >= 1:
            tz_scale = abs(_as_float(operands[0], 100.0)) or 100.0
            recorded_tiny_on_tf = False
        elif op == b"BT":
            in_text = True
            tm = _IDENTITY
        elif op == b"ET":
            in_text = False
            tm = _IDENTITY
        elif op == b"Tm" and len(operands) >= 6:
            tm = (
                _as_float(operands[0], 1.0),
                _as_float(operands[1], 0.0),
                _as_float(operands[2], 0.0),
                _as_float(operands[3], 1.0),
                _as_float(operands[4], 0.0),
                _as_float(operands[5], 0.0),
            )
            recorded_tiny_on_tf = False
        elif op in (b"Td", b"TD") and len(operands) >= 2:
            tx = _as_float(operands[0], 0.0)
            ty = _as_float(operands[1], 0.0)
            tm = _matmul_2d((1.0, 0.0, 0.0, 1.0, tx, ty), tm)
        elif op == b"Tf" and len(operands) >= 2:
            current_font_name = str(operands[0])
            current_tf_size = abs(_as_float(operands[1], 0.0))
            drawn_since_tf = False
            recorded_tiny_on_tf = False
            stats["tf_ops"] += 1
        elif op in _TEXT_SHOW_OPERATORS:
            if _has_visible_text_operand(operands, op):
                stats["text_draw_ops"] += 1
                if current_tf_size is not None and current_tf_size > 0:
                    drawn_since_tf = True
                    combined = _matmul_2d(tm, ctm)
                    scale_y = math.hypot(combined[2], combined[3])
                    scale_x = math.hypot(combined[0], combined[1]) * (tz_scale / 100.0)
                    if scale_x > 1e-6 and scale_y > 1e-6:
                        eff_scale = min(scale_x, scale_y)
                    else:
                        eff_scale = scale_y if scale_y > 1e-6 else scale_x
                    eff_pt = current_tf_size * (eff_scale if eff_scale > 1e-6 else 1.0)
                    _record_tiny_if_needed(eff_pt)
        elif op in _PAINT_OPERATORS:
            stats["paint_ops"] += 1
        elif op == b"Do" and len(operands) >= 1:
            xkey = str(operands[0])
            if xkey in image_meta_map:
                stats["image_ops"] += 1
                meta = image_meta_map[xkey]
                disp_w_pt = math.hypot(ctm[0], ctm[1])
                disp_h_pt = math.hypot(ctm[2], ctm[3])
                disp_w_in = disp_w_pt / _PT_PER_INCH if disp_w_pt > 1e-4 else 0.0
                disp_h_in = disp_h_pt / _PT_PER_INCH if disp_h_pt > 1e-4 else 0.0
                dpi_x = (meta["width_px"] / disp_w_in) if disp_w_in > 0 else 0.0
                dpi_y = (meta["height_px"] / disp_h_in) if disp_h_in > 0 else 0.0
                eff_dpi = min(dpi_x, dpi_y) if (dpi_x > 0 and dpi_y > 0) else max(dpi_x, dpi_y)
                placed_images_out.append(
                    {
                        "page": page_num,
                        "name": xkey,
                        "width_px": meta["width_px"],
                        "height_px": meta["height_px"],
                        "rendered_width_pt": round(disp_w_pt, 2),
                        "rendered_height_pt": round(disp_h_pt, 2),
                        "effective_dpi_x": round(dpi_x, 1),
                        "effective_dpi_y": round(dpi_y, 1),
                        "effective_dpi": round(eff_dpi, 1),
                        "placed": True,
                    }
                )
            elif xkey in form_xobj_map:
                form_obj = form_xobj_map[xkey]
                fmat = _IDENTITY
                raw_mat = _deref(form_obj.get("/Matrix"))
                if raw_mat and len(raw_mat) >= 6:
                    fmat = (
                        _as_float(raw_mat[0], 1.0),
                        _as_float(raw_mat[1], 0.0),
                        _as_float(raw_mat[2], 0.0),
                        _as_float(raw_mat[3], 1.0),
                        _as_float(raw_mat[4], 0.0),
                        _as_float(raw_mat[5], 0.0),
                    )
                sub_ctm = _matmul_2d(fmat, ctm)
                sub_img_map = dict(image_meta_map)
                sub_form_map = dict(form_xobj_map)
                if form_obj.get("/Resources") is not None:
                    _inspect_resources_fonts_and_xobjects(
                        form_obj.get("/Resources"),
                        page_num,
                        [],
                        sub_img_map,
                        sub_form_map,
                        set(),
                    )
                _walk_content_stream(
                    form_obj,
                    reader,
                    page_num,
                    sub_ctm,
                    sub_img_map,
                    sub_form_map,
                    min_font_pt,
                    tiny_fonts_out,
                    placed_images_out,
                    stats,
                    depth=depth + 1,
                )
        # Keep in_text / drawn_since_tf referenced cleanly for static clarity
        _ = (in_text, drawn_since_tf)


def run_pdf_visual_preflight(
    pdf_path: str,
    min_font_pt: float = 6.5,
    min_image_dpi: int = 300,
) -> Dict[str, Any]:
    """
    Execute a strictly read-only visual preflight audit on a rendered PDF using ``pypdf``.

    Audits:
      1. Page count, physical dimensions, paper-size labels, and dimension consistency.
      2. Type-3 bitmap font detection (``/Subtype == '/Type3'``).
      3. Effective rendered font sizes parsed from ``Tf`` + CTM/Tm operators (``< min_font_pt``).
      4. Embedded raster image pixel dimensions & estimated effective DPI (``< min_image_dpi``).
      5. Blank / near-empty page detection.
    """
    abs_path = os.path.abspath(str(pdf_path or ""))
    findings: List[Dict[str, Any]] = []

    if not pdf_path or not os.path.isfile(abs_path):
        findings.append(
            {
                "severity": "FAIL",
                "code": "PDF_MISSING",
                "page": None,
                "message": f"PDF file not found: {pdf_path!r}",
            }
        )
        return {
            "ok": False,
            "status": "FAIL",
            "pdf_path": abs_path,
            "page_count": 0,
            "pages": [],
            "dimensions_consistent": False,
            "type3_fonts": [],
            "tiny_fonts": [],
            "images": [],
            "low_dpi_images": [],
            "blank_pages": [],
            "min_font_pt_threshold": float(min_font_pt),
            "min_image_dpi_threshold": int(min_image_dpi),
            "findings": findings,
        }

    try:
        from pypdf import PdfReader
    except ImportError as exc:
        log_suppressed(_logger, "pypdf unavailable for run_pdf_visual_preflight", exc)
        findings.append(
            {
                "severity": "FAIL",
                "code": "PYPDF_UNAVAILABLE",
                "page": None,
                "message": "pypdf is required for PDF visual preflight.",
            }
        )
        return {
            "ok": False,
            "status": "FAIL",
            "pdf_path": abs_path,
            "page_count": 0,
            "pages": [],
            "dimensions_consistent": False,
            "type3_fonts": [],
            "tiny_fonts": [],
            "images": [],
            "low_dpi_images": [],
            "blank_pages": [],
            "min_font_pt_threshold": float(min_font_pt),
            "min_image_dpi_threshold": int(min_image_dpi),
            "findings": findings,
        }

    def _preflight_fail(code: str, message: str) -> Dict[str, Any]:
        findings.append(
            {
                "severity": "FAIL",
                "code": code,
                "page": None,
                "message": message,
            }
        )
        return {
            "ok": False,
            "status": "FAIL",
            "pdf_path": abs_path,
            "page_count": 0,
            "pages": [],
            "dimensions_consistent": False,
            "type3_fonts": [],
            "tiny_fonts": [],
            "images": [],
            "low_dpi_images": [],
            "blank_pages": [],
            "min_font_pt_threshold": float(min_font_pt),
            "min_image_dpi_threshold": int(min_image_dpi),
            "findings": findings,
        }

    try:
        reader = PdfReader(abs_path)
        if getattr(reader, "is_encrypted", False):
            dec_ok = False
            try:
                dec_ok = bool(reader.decrypt(""))
            except Exception as dec_exc:
                log_suppressed(_logger, f"Failed decrypting PDF {abs_path!r} with empty password", dec_exc)
                dec_ok = False
            if not dec_ok:
                return _preflight_fail(
                    "PDF_ENCRYPTED",
                    "PDF is password-protected/encrypted and cannot be preflighted without decryption.",
                )
        reader_pages = list(reader.pages)
    except Exception as exc:
        log_suppressed(_logger, f"pypdf failed reading {abs_path!r}", exc)
        return _preflight_fail("PDF_UNREADABLE", f"Unable to parse PDF: {exc}")

    pages_summary: List[Dict[str, Any]] = []
    type3_fonts: List[Dict[str, Any]] = []
    tiny_fonts: List[Dict[str, Any]] = []
    all_images: List[Dict[str, Any]] = []
    low_dpi_images: List[Dict[str, Any]] = []
    blank_pages: List[int] = []
    corrupt_stream_pages: List[int] = []
    dim_buckets: Set[Tuple[int, int]] = set()

    for idx, page in enumerate(reader_pages, start=1):
        try:
            mbox = page.mediabox
            user_unit = _as_float(page.get("/UserUnit"), 1.0)
            if not math.isfinite(user_unit) or user_unit <= 0:
                user_unit = 1.0
            w_pt = abs(float(mbox.width)) * user_unit
            h_pt = abs(float(mbox.height)) * user_unit
        except Exception as pg_exc:
            log_suppressed(_logger, f"Corrupt page geometry on page {idx}", pg_exc)
            corrupt_stream_pages.append(idx)
            continue

        dim_buckets.add((int(round(w_pt)), int(round(h_pt))))
        size_label = _classify_page_size(w_pt, h_pt)

        page_type3: List[Dict[str, Any]] = []
        image_meta_map: Dict[str, Dict[str, Any]] = {}
        form_xobj_map: Dict[str, Any] = {}
        _inspect_resources_fonts_and_xobjects(
            page.get("/Resources"),
            idx,
            page_type3,
            image_meta_map,
            form_xobj_map,
            set(),
        )
        type3_fonts.extend(page_type3)

        page_tiny: List[Dict[str, Any]] = []
        page_placed_images: List[Dict[str, Any]] = []
        stats = {"tf_ops": 0, "text_draw_ops": 0, "paint_ops": 0, "image_ops": 0, "stream_errors": 0}
        init_ctm: _Matrix6 = (user_unit, 0.0, 0.0, user_unit, 0.0, 0.0)

        contents = page.get_contents()
        if contents is not None:
            _walk_content_stream(
                contents,
                reader,
                idx,
                init_ctm,
                image_meta_map,
                form_xobj_map,
                float(min_font_pt),
                page_tiny,
                page_placed_images,
                stats,
            )

        if stats.get("stream_errors", 0) > 0:
            corrupt_stream_pages.append(idx)

        # Fallback: include any image XObject declared in resources but not tracked via Do
        placed_names = {im["name"] for im in page_placed_images}
        for xname, meta in image_meta_map.items():
            if xname not in placed_names:
                est_dpi = (
                    min(
                        meta["width_px"] / max(0.1, w_pt / _PT_PER_INCH),
                        meta["height_px"] / max(0.1, h_pt / _PT_PER_INCH),
                    )
                    if (meta["width_px"] > 0 and meta["height_px"] > 0)
                    else 0.0
                )
                page_placed_images.append(
                    {
                        "page": idx,
                        "name": xname,
                        "width_px": meta["width_px"],
                        "height_px": meta["height_px"],
                        "rendered_width_pt": round(w_pt, 2),
                        "rendered_height_pt": round(h_pt, 2),
                        "effective_dpi_x": round(est_dpi, 1),
                        "effective_dpi_y": round(est_dpi, 1),
                        "effective_dpi": round(est_dpi, 1),
                        "placed": False,
                    }
                )

        tiny_fonts.extend(page_tiny)
        all_images.extend(page_placed_images)

        try:
            extracted_text = (page.extract_text() or "").strip()
        except Exception as exc:
            log_suppressed(_logger, f"pypdf extract_text failed on page {idx}", exc)
            extracted_text = ""

        # Blank or near-empty page detection (only count actually drawn images, not unplaced resource XObjects)
        is_blank = (
            len(extracted_text) == 0
            and stats["text_draw_ops"] == 0
            and stats["image_ops"] == 0
            and stats["paint_ops"] <= 1
            and stats.get("stream_errors", 0) == 0
        )
        if is_blank:
            blank_pages.append(idx)

        pages_summary.append(
            {
                "page": idx,
                "width_pt": round(w_pt, 2),
                "height_pt": round(h_pt, 2),
                "width_mm": round(w_pt * _MM_PER_INCH / _PT_PER_INCH, 2),
                "height_mm": round(h_pt * _MM_PER_INCH / _PT_PER_INCH, 2),
                "size_label": size_label,
                "text_chars": len(extracted_text),
                "image_count": len(page_placed_images),
                "type3_count": len(page_type3),
                "tiny_font_count": len(page_tiny),
                "is_blank": is_blank,
            }
        )

    # Emit actionable findings
    page_count = len(reader_pages)
    for csp in corrupt_stream_pages:
        findings.append(
            {
                "severity": "FAIL",
                "code": "CORRUPT_CONTENT_STREAM",
                "page": csp,
                "message": f"Page {csp}: Corrupted or undecodable PDF content stream.",
            }
        )
    if page_count == 0:
        findings.append(
            {
                "severity": "FAIL",
                "code": "EMPTY_PDF",
                "page": None,
                "message": "PDF contains 0 pages.",
            }
        )

    dims_consistent = len(dim_buckets) <= 1
    if not dims_consistent:
        findings.append(
            {
                "severity": "WARN",
                "code": "INCONSISTENT_PAGE_SIZES",
                "page": None,
                "message": f"Detected {len(dim_buckets)} distinct page dimensions across {page_count} pages.",
            }
        )

    for t3 in type3_fonts:
        findings.append(
            {
                "severity": "FAIL",
                "code": "TYPE3_BITMAP_FONT",
                "page": t3["page"],
                "message": (
                    f"Page {t3['page']}: Type-3 bitmap font detected ({t3['base_font']}). "
                    "Embed Type-42/TrueType/Type-1 vector fonts for crisp print zoom."
                ),
                "detail": t3,
            }
        )

    for tf in tiny_fonts:
        findings.append(
            {
                "severity": "FAIL",
                "code": "TINY_FONT_SIZE",
                "page": tf["page"],
                "message": (
                    f"Page {tf['page']}: Rendered font size {tf['effective_pt']:.2f} pt "
                    f"is below the {float(min_font_pt):.2f} pt legibility floor ({tf['font']})."
                ),
                "detail": tf,
            }
        )

    for im in all_images:
        if 0 < im["effective_dpi"] < float(min_image_dpi):
            low_dpi_images.append(im)
            sev = "FAIL" if im["effective_dpi"] < 150.0 else "WARN"
            findings.append(
                {
                    "severity": sev,
                    "code": "LOW_IMAGE_DPI",
                    "page": im["page"],
                    "message": (
                        f"Page {im['page']}: Raster image {im['name']} "
                        f"({im['width_px']}x{im['height_px']} px) has estimated effective resolution "
                        f"{im['effective_dpi']:.1f} DPI (< {int(min_image_dpi)} DPI print target)."
                    ),
                    "detail": im,
                }
            )

    for bp in blank_pages:
        findings.append(
            {
                "severity": "WARN",
                "code": "BLANK_PAGE",
                "page": bp,
                "message": f"Page {bp}: Blank or near-empty page detected (no text, images, or artwork).",
            }
        )

    severities = {f["severity"] for f in findings}
    if "FAIL" in severities:
        status = "FAIL"
    elif "WARN" in severities:
        status = "WARN"
    else:
        status = "PASS"

    return {
        "ok": status != "FAIL",
        "status": status,
        "pdf_path": abs_path,
        "page_count": page_count,
        "pages": pages_summary,
        "dimensions_consistent": dims_consistent,
        "type3_fonts": type3_fonts,
        "tiny_fonts": tiny_fonts,
        "images": all_images,
        "low_dpi_images": low_dpi_images,
        "blank_pages": blank_pages,
        "min_font_pt_threshold": float(min_font_pt),
        "min_image_dpi_threshold": int(min_image_dpi),
        "findings": findings,
    }


__all__ = [
    "PAPER_STOCK_CALIPER_IN",
    "SPINE_TEXT_MIN_PAGES",
    "detect_ghostscript",
    "convert_to_pdfa2b",
    "calculate_paperback_cover_specs",
    "run_pdf_visual_preflight",
]
