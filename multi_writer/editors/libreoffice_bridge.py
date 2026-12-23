"""
Multi-Writer — Optional Local LibreOffice (`soffice`) 1:1 Print Preview Bridge
======================================================================
Module:       multi_writer.editors.libreoffice_bridge
Layer:        Editors
License:      MIT (Commercial-Safe, Clean-Room Open Source; invokes optional
              user-installed MPLv2 LibreOffice strictly as an external subprocess)
Dependencies: Python stdlib (os, pathlib, re, shutil, subprocess, sys, tempfile, typing);
              optional pypdf; optional local `soffice` / `pdftoppm` / `gs`

Purpose:
    Provides an isolated, 100% offline local subprocess bridge to LibreOffice
    (`soffice`) for 1:1 DOCX-to-PDF print-layout preview and optional PDF page
    rasterization to PNG via local `pdftoppm` or Ghostscript (`gs`).

Key Invariants & Design Notes:
    - Always runs LibreOffice with an isolated temporary user profile
      (`-env:UserInstallation=file://<tmp_profile>`) and cleans it up in a
      `finally` block so it never conflicts with or locks a user's open
      LibreOffice desktop session.
    - Strictly local subprocess execution (`shell=False`, zero network calls,
      zero shell interpolation).
    - Degrades gracefully with an informative unavailable notice when `soffice`,
      `pdftoppm`, or `gs` is not installed.
    - Zero silent `except ...: pass` blocks (all recoveries use `log_suppressed`).
"""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional, Sequence

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("editors.libreoffice_bridge")

_UNAVAILABLE_NOTICE = (
    "LibreOffice (soffice) was not detected on this system. "
    "Install LibreOffice (free, offline, MPLv2) locally to enable 1:1 print preview, "
    "or switch to the built-in Paginated Print Layout canvas."
)

_PDF_PAGE_TYPE_RE = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")


def _standard_libreoffice_paths() -> List[str]:
    """Return ordered OS-standard installation locations for `soffice`."""
    home = os.path.expanduser("~")
    candidates: List[str] = []

    if sys.platform.startswith("win"):
        prog_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        prog_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        candidates.extend([
            os.path.join(prog_files, "LibreOffice", "program", "soffice.exe"),
            os.path.join(prog_x86, "LibreOffice", "program", "soffice.exe"),
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ])
    elif sys.platform == "darwin":
        candidates.extend([
            "/Applications/LibreOffice.app/Contents/MacOS/soffice",
            os.path.join(home, "Applications", "LibreOffice.app", "Contents", "MacOS", "soffice"),
            "/opt/homebrew/bin/soffice",
            "/usr/local/bin/soffice",
        ])
    else:
        candidates.extend([
            "/usr/bin/soffice",
            "/usr/bin/libreoffice",
            "/usr/local/bin/soffice",
            "/usr/local/bin/libreoffice",
            "/snap/bin/libreoffice",
            "/opt/libreoffice/program/soffice",
            "/var/lib/flatpak/exports/bin/org.libreoffice.LibreOffice",
            os.path.join(home, ".local", "bin", "soffice"),
        ])

    return candidates


def detect_libreoffice(extra_candidates: Optional[Sequence[str]] = None) -> Optional[str]:
    """
    Detect a locally installed LibreOffice (`soffice`) binary.

    Checks `PATH` (`soffice`, `libreoffice`) first, followed by standard
    Linux / macOS / Windows install locations and any caller-supplied paths.
    Returns the absolute path if found, else `None`.
    """
    for exe_name in ("soffice", "libreoffice"):
        found = shutil.which(exe_name)
        if found:
            return found

    candidates: List[str] = []
    if extra_candidates:
        candidates.extend(str(p) for p in extra_candidates if p)
    candidates.extend(_standard_libreoffice_paths())

    for path in candidates:
        try:
            if path and os.path.isfile(path):
                return path
        except OSError as exc:
            log_suppressed(_logger, f"Could not probe LibreOffice candidate {path!r}", exc)

    return None


def _count_pdf_pages(pdf_path: str) -> int:
    """Count pages in a local PDF using `pypdf` if available, falling back to a binary `/Type /Page` scan."""
    if not pdf_path or not os.path.isfile(pdf_path):
        return 0
    try:
        from pypdf import PdfReader

        reader = PdfReader(pdf_path)
        return len(reader.pages)
    except Exception as exc:
        log_suppressed(_logger, f"pypdf page count unavailable for {pdf_path!r}; using pure-Python scan", exc)

    try:
        with open(pdf_path, "rb") as fh:
            data = fh.read(20 * 1024 * 1024)
        matches = _PDF_PAGE_TYPE_RE.findall(data)
        if matches:
            return len(matches)
        return 1 if data.startswith(b"%PDF") else 0
    except OSError as exc:
        log_suppressed(_logger, f"Could not read PDF for page count: {pdf_path!r}", exc)
        return 0


def build_soffice_convert_command(
    soffice_bin: str,
    docx_path: str,
    output_dir: str,
    profile_dir: str,
) -> List[str]:
    """Construct the hardened, isolated-profile LibreOffice headless PDF conversion argv list."""
    profile_uri = pathlib.Path(os.path.abspath(profile_dir)).as_uri()
    return [
        str(soffice_bin),
        "--headless",
        "--norestore",
        "--nolockcheck",
        f"-env:UserInstallation={profile_uri}",
        "--convert-to",
        "pdf",
        "--outdir",
        os.path.abspath(output_dir),
        os.path.abspath(docx_path),
    ]


def render_docx_to_pdf_1to1(
    docx_path: str,
    output_dir: str,
    timeout_sec: int = 60,
    *,
    soffice_bin: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Convert a local `.docx` (or `.odt`) file to a 1:1 print-preview PDF via local LibreOffice.

    Uses an isolated temporary `UserInstallation` profile so it never locks or
    interferes with a user's active LibreOffice window, and always cleans up the
    temporary profile directory upon completion, timeout, or error.

    Returns:
        `{ok, pdf_path, page_count, engine, available, error}`
    """
    resolved_bin = soffice_bin or detect_libreoffice()
    if not resolved_bin:
        return {
            "ok": False,
            "pdf_path": None,
            "page_count": 0,
            "engine": "libreoffice",
            "available": False,
            "error": _UNAVAILABLE_NOTICE,
        }

    if not docx_path or not os.path.isfile(docx_path):
        return {
            "ok": False,
            "pdf_path": None,
            "page_count": 0,
            "engine": "libreoffice",
            "available": True,
            "error": f"Input document not found: {docx_path}",
        }

    abs_out = os.path.abspath(output_dir)
    os.makedirs(abs_out, exist_ok=True)
    timeout_val = max(1, int(timeout_sec))

    profile_dir = tempfile.mkdtemp(prefix="mw_lo_profile_")
    try:
        cmd = build_soffice_convert_command(resolved_bin, docx_path, abs_out, profile_dir)
        proc_env = os.environ.copy()
        if os.name == "posix":
            proc_env["HOME"] = profile_dir
        proc_env["SAL_USE_VCLPLUGIN"] = "svp"

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_val,
            check=False,
            env=proc_env,
        )

        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or "").strip()
            if not err_msg:
                err_msg = f"LibreOffice exited with status code {proc.returncode}."
            return {
                "ok": False,
                "pdf_path": None,
                "page_count": 0,
                "engine": "libreoffice",
                "available": True,
                "error": err_msg,
            }

        stem = os.path.splitext(os.path.basename(docx_path))[0]
        expected_pdf = os.path.join(abs_out, f"{stem}.pdf")
        if not os.path.isfile(expected_pdf):
            return {
                "ok": False,
                "pdf_path": None,
                "page_count": 0,
                "engine": "libreoffice",
                "available": True,
                "error": f"LibreOffice completed but expected PDF was not created: {expected_pdf}",
            }

        page_count = _count_pdf_pages(expected_pdf)
        return {
            "ok": True,
            "pdf_path": expected_pdf,
            "page_count": page_count,
            "engine": "libreoffice",
            "available": True,
            "error": None,
        }
    except subprocess.TimeoutExpired as exc:
        log_suppressed(_logger, f"LibreOffice PDF conversion timed out after {timeout_val}s", exc)
        return {
            "ok": False,
            "pdf_path": None,
            "page_count": 0,
            "engine": "libreoffice",
            "available": True,
            "error": f"LibreOffice 1:1 render timed out after {timeout_val}s.",
        }
    except OSError as exc:
        log_suppressed(_logger, f"LibreOffice subprocess execution failed for {docx_path!r}", exc)
        return {
            "ok": False,
            "pdf_path": None,
            "page_count": 0,
            "engine": "libreoffice",
            "available": True,
            "error": f"Failed to launch LibreOffice: {exc}",
        }
    finally:
        if os.path.isdir(profile_dir):
            try:
                shutil.rmtree(profile_dir)
            except OSError as exc:
                log_suppressed(_logger, f"Could not remove isolated LibreOffice profile {profile_dir!r}", exc)


def _natural_page_sort_key(filepath: str) -> tuple:
    base = os.path.basename(filepath)
    nums = [int(tok) for tok in re.findall(r"\d+", base)]
    return (nums[-1] if nums else 0, base)


def render_pdf_pages_to_png(
    pdf_path: str,
    output_dir: str,
    dpi: int = 150,
    max_pages: int = 20,
    *,
    timeout_sec: int = 60,
) -> List[str]:
    """
    Rasterize pages of a local PDF into PNG files using local `pdftoppm` or Ghostscript (`gs`).

    Returns an ordered list of generated PNG paths (empty list if neither rasterizer
    is installed or on error). Never uses `shell=True`.
    """
    if not pdf_path or not os.path.isfile(pdf_path):
        return []

    safe_dpi = max(72, min(600, int(dpi)))
    safe_max = max(1, min(200, int(max_pages)))
    timeout_val = max(1, int(timeout_sec))

    abs_out = os.path.abspath(output_dir)
    os.makedirs(abs_out, exist_ok=True)
    stem = re.sub(r"[^a-zA-Z0-9_-]", "_", os.path.splitext(os.path.basename(pdf_path))[0]) or "page"
    prefix = os.path.join(abs_out, f"{stem}_p")

    pdftoppm_bin = shutil.which("pdftoppm")
    gs_bin = shutil.which("gs") or shutil.which("gswin64c") or shutil.which("gswin32c")

    cmd: Optional[List[str]] = None
    if pdftoppm_bin:
        cmd = [
            pdftoppm_bin,
            "-png",
            "-r",
            str(safe_dpi),
            "-f",
            "1",
            "-l",
            str(safe_max),
            os.path.abspath(pdf_path),
            prefix,
        ]
    elif gs_bin:
        cmd = [
            gs_bin,
            "-dSAFER",
            "-dBATCH",
            "-dNOPAUSE",
            "-q",
            "-sDEVICE=png16m",
            f"-r{safe_dpi}",
            "-dFirstPage=1",
            f"-dLastPage={safe_max}",
            f"-sOutputFile={prefix}_%03d.png",
            os.path.abspath(pdf_path),
        ]
    else:
        return []

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_val,
            check=False,
        )
        if proc.returncode != 0:
            log_suppressed(
                _logger,
                f"PDF-to-PNG rasterizer exited {proc.returncode}: {(proc.stderr or '').strip()}",
                RuntimeError(f"exit {proc.returncode}"),
            )
            return []
    except (subprocess.TimeoutExpired, OSError) as exc:
        log_suppressed(_logger, f"PDF-to-PNG rasterization failed for {pdf_path!r}", exc)
        return []

    pngs = [
        os.path.join(abs_out, fn)
        for fn in os.listdir(abs_out)
        if fn.startswith(f"{stem}_p") and fn.lower().endswith(".png")
    ]
    pngs.sort(key=_natural_page_sort_key)
    return pngs[:safe_max]


class LibreOfficeBridge:
    """Class facade around the local LibreOffice (`soffice`) 1:1 Print Preview Bridge."""

    UNAVAILABLE_NOTICE = _UNAVAILABLE_NOTICE

    @staticmethod
    def detect_libreoffice(extra_candidates: Optional[Sequence[str]] = None) -> Optional[str]:
        return detect_libreoffice(extra_candidates=extra_candidates)

    @staticmethod
    def is_available() -> bool:
        return detect_libreoffice() is not None

    @staticmethod
    def build_convert_command(
        soffice_bin: str,
        docx_path: str,
        output_dir: str,
        profile_dir: str,
    ) -> List[str]:
        return build_soffice_convert_command(soffice_bin, docx_path, output_dir, profile_dir)

    @staticmethod
    def render_docx_to_pdf_1to1(
        docx_path: str,
        output_dir: str,
        timeout_sec: int = 60,
        *,
        soffice_bin: Optional[str] = None,
    ) -> Dict[str, Any]:
        return render_docx_to_pdf_1to1(
            docx_path,
            output_dir,
            timeout_sec=timeout_sec,
            soffice_bin=soffice_bin,
        )

    @staticmethod
    def render_pdf_pages_to_png(
        pdf_path: str,
        output_dir: str,
        dpi: int = 150,
        max_pages: int = 20,
        *,
        timeout_sec: int = 60,
    ) -> List[str]:
        return render_pdf_pages_to_png(
            pdf_path,
            output_dir,
            dpi=dpi,
            max_pages=max_pages,
            timeout_sec=timeout_sec,
        )

    @staticmethod
    def count_pdf_pages(pdf_path: str) -> int:
        return _count_pdf_pages(pdf_path)


__all__ = [
    "detect_libreoffice",
    "build_soffice_convert_command",
    "render_docx_to_pdf_1to1",
    "render_pdf_pages_to_png",
    "LibreOfficeBridge",
]
