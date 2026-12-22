"""
Multi-Writer — Dual-Engine Overleaf PDF <-> Native Word DOCX Compiler
======================================================================
Module:       multiwriter.compiler
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (subprocess, zipfile, xml.etree, tempfile); multiwriter.parser/docx_engine/auditor

Purpose:
    Orchestrates end-to-end compilation from a single Overleaf `.zip`, modular
    LaTeX directory, or `.tex` entrypoint into BOTH an Overleaf-compatible PDF
    (native TeX, bundled Tectonic, LibreOffice DOCX-exact, or pure-Python
    PDF-1.4 fallback) and a native ISO/IEC 29500 `.docx`, certifying parity.

Key Invariants & Design Notes:
    - Hardens every TeX subprocess with `openin_any=p`, `openout_any=p`,
      `-no-shell-escape`, and strict filename metacharacter rejection.
    - Respects empty `PATH=""` during engine discovery so bare-PC machines and
      CI tests deterministically fall back to `docx-exact` or pure-Python `builtin`.
    - Shares `.aux` label maps between the LaTeX PDF and Word DOCX passes when
      a native TeX engine runs first so equation/figure/table numbering matches 1:1.
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from multiwriter.parser.overleaf_project import (
    OverleafProject,
    expand_tex_inputs,
    find_main_tex,
    is_chapter_based_documentclass,
    load_overleaf_project,
    safe_extract_zip,
)
from multiwriter.parser.latex_ast import (
    TikzBlock,
    expand_user_macros,
    extract_document_layout,
    extract_user_macros,
    parse_latex_document,
    parse_latex_table_block_rich,
    strip_nested_subfloats,
)
from multiwriter.parser.tikz_renderer import extract_tikz_preamble_extras
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity


_VALID_PDF_ENGINES = ("auto", "latex", "tectonic", "docx-exact", "builtin")


_UNSAFE_TEX_FILENAME_RE = re.compile(r"[`$;\"'&|<>()\n\r\x00/\\]")

_FILE_LINE_ERROR_RE = re.compile(
    r"^(?!(?:https?|ftp|mailto):)(?!\s)(?!\d{1,4}[-/:]\d{1,2})"
    r"([^\s:][^:\n]*[A-Za-z./\\][^:\n]*):(\d+):\s+(.+)$"
)
_NON_ERROR_MSG_RE = re.compile(
    r"^(?:(?:LaTeX|pdfTeX|LuaTeX|XeTeX|Package\s+\S+|Class\s+\S+|Font|BibTeX|Biber)\s+)?"
    r"(?:Warning|Info|Note)\b|^(?:Overfull|Underfull)\s+\\(?:h|v)box\b",
    re.IGNORECASE,
)


def _validate_safe_tex_filename(tex_name: str) -> None:
    """Reject TeX entry filenames with shell metacharacters or path separators."""
    if not tex_name or _UNSAFE_TEX_FILENAME_RE.search(tex_name):
        raise ValueError(f"Unsafe TeX filename blocked: {tex_name!r}")


def _build_tex_env(project_dir: str) -> Dict[str, str]:
    """Prepare hardened TeX environment with openin_any=p, openout_any=p, and local .texmf."""
    # Paranoid openin_any/openout_any prevents TeX primitives from reading/writing outside project_dir
    env = os.environ.copy()
    env["openin_any"] = "p"
    env["openout_any"] = "p"
    cur_path = env.get("PATH", "")
    local_bin = os.path.expanduser("~/.local/bin")
    if cur_path and os.path.isdir(local_bin) and local_bin not in cur_path.split(os.pathsep):
        env["PATH"] = f"{local_bin}{os.pathsep}{cur_path}"
    texmf = os.path.join(project_dir, ".texmf")
    if os.path.isdir(texmf):
        prev_tex = env.get("TEXINPUTS", "")
        env["TEXINPUTS"] = f".:./.texmf//:{prev_tex}"
        prev_idx = env.get("INDEXSTYLE", "")
        env["INDEXSTYLE"] = f".:./.texmf//:{prev_idx}"
    return env


def discover_tex_engines(search_path: Optional[str] = None) -> Dict[str, Any]:
    """Discover local rootless Tectonic, PATH TeX engines, Windows MiKTeX/TeX Live, and LibreOffice.

    Respects explicit empty `search_path=""` or empty `os.environ["PATH"]=""` so bare-PC environments
    and unit tests cleanly fall back to `docx-exact` or `builtin` PDF generation.
    """
    raw_path = os.environ.get("PATH", "") if search_path is None else search_path
    path_parts = [p for p in raw_path.split(os.pathsep) if p] if raw_path else []

    # Append ~/.local/bin only when PATH is non-empty (standard user-space binaries)
    if path_parts:
        local_bin = os.path.expanduser("~/.local/bin")
        if os.path.isdir(local_bin) and local_bin not in path_parts:
            path_parts.insert(0, local_bin)

    # Standard Windows MiKTeX / TeX Live / LibreOffice and macOS TeXbin search dirs
    extra_dirs: List[str] = []
    local_app = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", "")
    prog_files_x86 = os.environ.get("ProgramFiles(x86)", "")
    if local_app:
        extra_dirs.append(os.path.join(local_app, "Programs", "MiKTeX", "miktex", "bin", "x64"))
        extra_dirs.append(os.path.join(local_app, "Programs", "MiKTeX", "miktex", "bin"))
    if prog_files:
        extra_dirs.append(os.path.join(prog_files, "MiKTeX", "miktex", "bin", "x64"))
        extra_dirs.append(os.path.join(prog_files, "LibreOffice", "program"))
    if prog_files_x86:
        extra_dirs.append(os.path.join(prog_files_x86, "MiKTeX", "miktex", "bin"))
        extra_dirs.append(os.path.join(prog_files_x86, "LibreOffice", "program"))
    if os.name == "nt":
        for pat in (r"C:\texlive\*\bin\windows", r"C:\texlive\*\bin\win32"):
            for d in sorted(glob.glob(pat), reverse=True):
                extra_dirs.append(d)
    elif sys.platform == "darwin" and path_parts:
        extra_dirs.extend(["/Library/TeX/texbin", "/Applications/LibreOffice.app/Contents/MacOS"])

    for ed in extra_dirs:
        if ed and os.path.isdir(ed) and ed not in path_parts:
            path_parts.append(ed)

    effective_path = os.pathsep.join(path_parts)

    def _which(bin_name: str) -> Optional[str]:
        if not effective_path:
            return None
        return shutil.which(bin_name, path=effective_path)

    # Check rootless bundled / user-space Tectonic locations
    app_roots: List[str] = [
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..")),
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        app_roots.insert(0, os.path.abspath(meipass))
    if getattr(sys, "frozen", False):
        app_roots.insert(0, os.path.dirname(os.path.abspath(sys.executable)))

    tectonic_candidates: List[str] = []
    typst_candidates: List[str] = []
    env_bundle = os.environ.get("MULTIWRITER_TEX_BUNDLE", "").strip()
    if env_bundle:
        tectonic_candidates.append(env_bundle)
        tectonic_candidates.append(os.path.join(env_bundle, "tectonic"))
        tectonic_candidates.append(os.path.join(env_bundle, "tectonic.exe"))
        typst_candidates.append(os.path.join(env_bundle, "typst"))
        typst_candidates.append(os.path.join(env_bundle, "typst.exe"))
    for root in app_roots:
        tectonic_candidates.append(os.path.join(root, "tex_bundle", "tectonic"))
        tectonic_candidates.append(os.path.join(root, "tex_bundle", "tectonic.exe"))
        typst_candidates.append(os.path.join(root, "tex_bundle", "typst"))
        typst_candidates.append(os.path.join(root, "tex_bundle", "typst.exe"))
    if local_app:
        tectonic_candidates.append(os.path.join(local_app, "Multi-Writer", "tex_bundle", "tectonic.exe"))
        tectonic_candidates.append(os.path.join(local_app, "Multi-Writer", "tex_bundle", "tectonic"))
        typst_candidates.append(os.path.join(local_app, "Multi-Writer", "tex_bundle", "typst.exe"))
        typst_candidates.append(os.path.join(local_app, "Multi-Writer", "tex_bundle", "typst"))
    user_share_bundle = os.path.expanduser("~/.local/share/multi-writer/tex_bundle")
    tectonic_candidates.append(os.path.join(user_share_bundle, "tectonic"))
    tectonic_candidates.append(os.path.join(user_share_bundle, "tectonic.exe"))
    typst_candidates.append(os.path.join(user_share_bundle, "typst"))
    typst_candidates.append(os.path.join(user_share_bundle, "typst.exe"))

    bundled_tectonic: Optional[str] = None
    for cand in tectonic_candidates:
        if cand and os.path.isfile(cand):
            bundled_tectonic = os.path.abspath(cand)
            break

    bundled_typst: Optional[str] = None
    for cand in typst_candidates:
        if cand and os.path.isfile(cand):
            bundled_typst = os.path.abspath(cand)
            break

    latexmk_bin = _which("latexmk")
    pdflatex_bin = _which("pdflatex")
    xelatex_bin = _which("xelatex")
    lualatex_bin = _which("lualatex")
    path_tectonic = _which("tectonic")
    tectonic_bin = bundled_tectonic or path_tectonic
    path_typst = _which("typst")
    typst_bin = bundled_typst or path_typst
    biber_bin = _which("biber")
    makeindex_bin = _which("makeindex")
    libreoffice_bin = _which("soffice") or _which("libreoffice")
    pdftoppm_bin = _which("pdftoppm")
    gs_bin = _which("gs") or _which("gswin64c") or _which("gswin32c")

    available_tex: List[str] = []
    if latexmk_bin:
        available_tex.append("latexmk")
    if pdflatex_bin:
        available_tex.append("pdflatex")
    if tectonic_bin:
        available_tex.append("tectonic")
    if xelatex_bin:
        available_tex.append("xelatex")
    if lualatex_bin:
        available_tex.append("lualatex")

    preferred_tex = available_tex[0] if available_tex else None
    has_latex_family = any(x in available_tex for x in ("latexmk", "pdflatex", "xelatex", "lualatex"))

    if has_latex_family:
        rec_mode = "latex"
    elif tectonic_bin:
        rec_mode = "tectonic"
    elif libreoffice_bin:
        rec_mode = "docx-exact"
    else:
        rec_mode = "builtin"

    return {
        "bundled_tectonic": bundled_tectonic,
        "tectonic": tectonic_bin,
        "bundled_typst": bundled_typst,
        "typst": typst_bin,
        "has_typst": bool(typst_bin),
        "latexmk": latexmk_bin,
        "pdflatex": pdflatex_bin,
        "xelatex": xelatex_bin,
        "lualatex": lualatex_bin,
        "biber": biber_bin,
        "makeindex": makeindex_bin,
        "libreoffice": libreoffice_bin,
        "soffice": libreoffice_bin,
        "pdftoppm": pdftoppm_bin,
        "gs": gs_bin,
        "available_tex_engines": available_tex,
        "preferred_tex_engine": preferred_tex,
        "has_native_tex": bool(available_tex),
        "has_libreoffice": bool(libreoffice_bin),
        "recommended_mode": rec_mode,
    }


def _pdf_sanitize_text(text: str) -> str:
    """Normalize Unicode symbols cleanly into WinAnsi-safe text for the pure-Python PDF-1.4 writer."""
    if not text:
        return ""
    repl = [
        ("\u2014", "--"), ("\u2013", "-"), ("\u2212", "-"), ("\u00a0", " "),
        ("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'),
        ("\u2265", ">="), ("\u2264", "<="), ("\u2260", "!="), ("\u2248", "~="),
        ("\u2261", "==="), ("\u2243", "~="), ("\u00b1", "+/-"), ("\u00d7", "x"),
        ("\u00b7", "*"), ("\u2192", "->"), ("\u2190", "<-"), ("\u21d2", "=>"),
        ("\u21d4", "<=>"), ("\u221e", "inf"), ("\u221a", "sqrt"), ("\u2211", "sum"),
        ("\u220f", "prod"), ("\u222b", "int"), ("\u2202", "d"), ("\u2207", "nabla"),
        ("\u2208", " in "), ("\u2209", " not in "), ("\u2282", " subset "),
        ("\u2286", " subseteq "), ("\u222a", " U "), ("\u2229", " cap "),
        ("\u2026", "..."), ("\u22ef", "..."), ("\u2022", "*"),
        ("\u03b1", "alpha"), ("\u03b2", "beta"), ("\u03b3", "gamma"), ("\u03b4", "delta"),
        ("\u03b5", "epsilon"), ("\u03b8", "theta"), ("\u03bb", "lambda"), ("\u03bc", "mu"),
        ("\u03c0", "pi"), ("\u03c1", "rho"), ("\u03c3", "sigma"), ("\u03c4", "tau"),
        ("\u03c6", "phi"), ("\u03c7", "chi"), ("\u03c8", "psi"), ("\u03c9", "omega"),
        ("\u0394", "Delta"), ("\u03a3", "Sigma"), ("\u03a9", "Omega"),
        ("\u00b2", "2"), ("\u00b3", "3"), ("\u00b9", "1"), ("\u2070", "0"),
        ("\u2080", "0"), ("\u2081", "1"), ("\u2082", "2"), ("\u2083", "3"),
    ]
    out = text
    for old, new in repl:
        out = out.replace(old, new)
    # Keep printable ASCII + WinAnsi Latin-1 characters cleanly
    return out.encode("cp1252", errors="replace").decode("cp1252")


def _pdf_escape_literal(s: str) -> bytes:
    """Escape a WinAnsi string for inclusion inside PDF `(...)` string literals."""
    raw = _pdf_sanitize_text(s).encode("cp1252", errors="replace")
    buf = bytearray()
    for b in raw:
        if b in (ord("\\"), ord("("), ord(")")):
            buf.append(ord("\\"))
            buf.append(b)
        elif b < 32:
            buf.append(32)
        else:
            buf.append(b)
    return bytes(buf)


def _wrap_pdf_lines(text: str, max_chars: int) -> List[str]:
    """Word-wrap paragraph text cleanly to `max_chars` preserving explicit newlines."""
    max_c = max(20, int(max_chars))
    out_lines: List[str] = []
    for raw_line in (text or "").splitlines():
        words = raw_line.split()
        if not words:
            continue
        cur = words[0]
        for w in words[1:]:
            if len(cur) + 1 + len(w) <= max_c:
                cur = f"{cur} {w}"
            else:
                out_lines.append(cur)
                cur = w
        out_lines.append(cur)
    return out_lines


def render_docx_to_builtin_pdf(
    docx_path: str,
    output_pdf: str,
    layout: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Generate a real, standards-compliant multi-page PDF-1.4 directly from a `.docx` using pure Python.

    Produces a genuine `pypdf.PdfReader`-readable multi-page PDF honoring page dimensions, margins,
    headings, page breaks, body paragraphs, tables, captions, and equation text with ZERO external binaries.
    """
    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    W = f"{{{W_NS}}}"
    M = f"{{{M_NS}}}"

    # Determine page dimensions & margins in PostScript points (72 pt = 1 in)
    w_pt = 595.28
    h_pt = 841.89
    m_top = 72.0
    m_bot = 72.0
    m_left = 86.4
    m_right = 72.0
    base_font_pt = float((layout or {}).get("base_font_size_pt", 11.0))
    line_spacing = float((layout or {}).get("line_spacing", 1.35))

    if layout:
        if "page_width_mm" in layout and "page_height_mm" in layout:
            w_pt = float(layout["page_width_mm"]) * 72.0 / 25.4
            h_pt = float(layout["page_height_mm"]) * 72.0 / 25.4
        elif "page_width_in" in layout and "page_height_in" in layout:
            w_pt = float(layout["page_width_in"]) * 72.0
            h_pt = float(layout["page_height_in"]) * 72.0
        if layout.get("orientation") == "landscape" and w_pt < h_pt:
            w_pt, h_pt = h_pt, w_pt
        m_mm = layout.get("margins_mm")
        if isinstance(m_mm, dict) and all(k in m_mm for k in ("top", "bottom", "left", "right")):
            m_top = float(m_mm["top"]) * 72.0 / 25.4
            m_bot = float(m_mm["bottom"]) * 72.0 / 25.4
            m_left = float(m_mm["left"]) * 72.0 / 25.4
            m_right = float(m_mm["right"]) * 72.0 / 25.4

    blocks: List[Dict[str, Any]] = []
    with zipfile.ZipFile(docx_path, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
        # Read actual section dimensions from DOCX when layout wasn't explicitly passed
        sectPr = root.find(f".//{W}sectPr")
        if sectPr is not None and not layout:
            pgSz = sectPr.find(f"{W}pgSz")
            if pgSz is not None:
                try:
                    w_tw = int(pgSz.get(f"{W}w", "11906"))
                    h_tw = int(pgSz.get(f"{W}h", "16838"))
                    w_pt = w_tw / 20.0
                    h_pt = h_tw / 20.0
                except ValueError:
                    pass
            pgMar = sectPr.find(f"{W}pgMar")
            if pgMar is not None:
                try:
                    m_top = int(pgMar.get(f"{W}top", "1440")) / 20.0
                    m_bot = int(pgMar.get(f"{W}bottom", "1440")) / 20.0
                    m_left = int(pgMar.get(f"{W}left", "1728")) / 20.0
                    m_right = int(pgMar.get(f"{W}right", "1440")) / 20.0
                except ValueError:
                    pass

        def _extract_p_text(p_el: ET.Element) -> str:
            parts: List[str] = []
            for el in p_el.iter():
                if el.tag in (f"{W}t", f"{M}t") and el.text:
                    parts.append(el.text)
            return "".join(parts).strip()

        body = root.find(f"{W}body")
        if body is not None:
            for child in body:
                if child.tag == f"{W}p":
                    pPr = child.find(f"{W}pPr")
                    style_id = ""
                    pbb = False
                    if pPr is not None:
                        ps = pPr.find(f"{W}pStyle")
                        if ps is not None:
                            style_id = ps.get(f"{W}val", "")
                        if pPr.find(f"{W}pageBreakBefore") is not None:
                            pbb = True
                    has_br_page = any(
                        br.get(f"{W}type") == "page" for br in child.findall(f".//{W}br")
                    )
                    txt = _extract_p_text(child)
                    if pbb:
                        blocks.append({"kind": "pagebreak"})
                    if txt:
                        sl = style_id.lower()
                        if "heading1" in sl or sl == "title":
                            blocks.append({"kind": "heading", "level": 1, "text": txt})
                        elif "heading2" in sl:
                            blocks.append({"kind": "heading", "level": 2, "text": txt})
                        elif "heading3" in sl:
                            blocks.append({"kind": "heading", "level": 3, "text": txt})
                        elif "heading" in sl:
                            blocks.append({"kind": "heading", "level": 4, "text": txt})
                        elif "code" in sl:
                            blocks.append({"kind": "code", "text": txt})
                        elif "caption" in sl or "tablenote" in sl:
                            blocks.append({"kind": "caption", "text": txt})
                        else:
                            blocks.append({"kind": "body", "text": txt})
                    if has_br_page:
                        blocks.append({"kind": "pagebreak"})
                elif child.tag == f"{W}tbl":
                    for tr in child.findall(f"./{W}tr"):
                        cell_strs: List[str] = []
                        for tc in tr.findall(f"./{W}tc"):
                            ct = " ".join(_extract_p_text(tp) for tp in tc.findall(f".//{W}p"))
                            ct = re.sub(r"\s+", " ", ct).strip()
                            if ct:
                                cell_strs.append(ct)
                        if cell_strs:
                            blocks.append({"kind": "table_row", "text": "   ".join(cell_strs)})

    if not blocks:
        blocks.append({"kind": "body", "text": "Empty document."})

    # Layout into pages of PDF drawing commands
    usable_w = max(180.0, w_pt - m_left - m_right)
    pages_ops: List[List[bytes]] = [[]]
    y = h_pt - m_top
    page_has_content = False

    def _new_page() -> None:
        nonlocal y, page_has_content
        pages_ops.append([])
        y = h_pt - m_top
        page_has_content = False

    def _draw_line(font_key: str, font_sz: float, text_line: str, x_pos: float) -> None:
        nonlocal y, page_has_content
        line_h = font_sz * max(1.15, line_spacing)
        if y - line_h < m_bot + 16.0:
            _new_page()
        y -= font_sz
        esc = _pdf_escape_literal(text_line)
        op = b"BT /" + font_key.encode("ascii") + f" {font_sz:.1f} Tf 1 0 0 1 {x_pos:.2f} {y:.2f} Tm (".encode("ascii") + esc + b") Tj ET"
        pages_ops[-1].append(op)
        y -= (line_h - font_sz)
        page_has_content = True

    for blk in blocks:
        kind = blk["kind"]
        if kind == "pagebreak":
            if page_has_content:
                _new_page()
            continue

        txt = blk.get("text", "")
        if kind == "heading":
            lvl = blk.get("level", 1)
            fsz = {1: 16.0, 2: 13.5, 3: 12.0, 4: 11.0}.get(lvl, 11.5)
            sp_before = 12.0 if page_has_content else 0.0
            if y - sp_before - fsz * 2.2 < m_bot + 16.0 and page_has_content:
                _new_page()
            elif page_has_content:
                y -= sp_before
            max_chars = int(usable_w / (fsz * 0.54))
            for ln in _wrap_pdf_lines(txt, max_chars):
                _draw_line("F2", fsz, ln, m_left)
            y -= 4.0
        elif kind == "code":
            fsz = 8.5
            max_chars = int(usable_w / (fsz * 0.62))
            for ln in _wrap_pdf_lines(txt, max_chars):
                _draw_line("F3", fsz, ln, m_left + 8.0)
            y -= 3.0
        elif kind == "caption":
            fsz = 9.5
            max_chars = int(usable_w / (fsz * 0.52))
            for ln in _wrap_pdf_lines(txt, max_chars):
                _draw_line("F1", fsz, ln, m_left)
            y -= 4.0
        elif kind == "table_row":
            fsz = 9.0
            max_chars = int(usable_w / (fsz * 0.52))
            for ln in _wrap_pdf_lines(txt, max_chars):
                _draw_line("F1", fsz, ln, m_left + 4.0)
            y -= 2.0
        else:
            fsz = max(8.0, min(18.0, base_font_pt))
            max_chars = int(usable_w / (fsz * 0.52))
            for ln in _wrap_pdf_lines(txt, max_chars):
                _draw_line("F1", fsz, ln, m_left)
            y -= 5.0

    # Drop trailing empty page if an explicit pagebreak ended the document
    if len(pages_ops) > 1 and not pages_ops[-1]:
        pages_ops.pop()

    total_pages = len(pages_ops)
    for p_idx, ops in enumerate(pages_ops, start=1):
        footer_txt = str(p_idx)
        fx = max(m_left, w_pt / 2.0 - 4.0)
        fy = max(18.0, m_bot / 2.0)
        ops.append(
            b"BT /F1 9.0 Tf 1 0 0 1 "
            + f"{fx:.2f} {fy:.2f} Tm (".encode("ascii")
            + _pdf_escape_literal(footer_txt)
            + b") Tj ET"
        )

    # Assemble standards-compliant PDF-1.4 binary with exact byte-offset xref table
    objects: List[bytes] = []
    # Obj 1: Catalog, Obj 2: Pages (placeholder filled below), Obj 3-5: Fonts
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")  # placeholder for obj 2
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")

    page_obj_ids: List[int] = []
    for ops in pages_ops:
        stream_data = b"\n".join(ops) + b"\n"
        content_obj_id = len(objects) + 1
        objects.append(
            f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"endstream"
        )
        page_obj_id = len(objects) + 1
        page_obj_ids.append(page_obj_id)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w_pt:.2f} {h_pt:.2f}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> "
            f"/Contents {content_obj_id} 0 R >>".encode("ascii")
        )

    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>".encode("ascii")

    os.makedirs(os.path.dirname(os.path.abspath(output_pdf)), exist_ok=True)
    pdf_buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: List[int] = [0]
    for obj_idx, obj_body in enumerate(objects, start=1):
        offsets.append(len(pdf_buf))
        pdf_buf.extend(f"{obj_idx} 0 obj\n".encode("ascii"))
        pdf_buf.extend(obj_body)
        pdf_buf.extend(b"\nendobj\n")

    xref_pos = len(pdf_buf)
    pdf_buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf_buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf_buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf_buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )

    with open(output_pdf, "wb") as fh:
        fh.write(pdf_buf)

    pages_verified = total_pages
    try:
        from pypdf import PdfReader
        pages_verified = len(PdfReader(output_pdf).pages)
    except Exception:
        pass

    return {
        "passed": os.path.isfile(output_pdf) and os.path.getsize(output_pdf) > 200,
        "pdf_path": os.path.abspath(output_pdf),
        "pages": pages_verified,
        "engine": "builtin",
        "pdf_engine_used": "builtin",
        "returncode": 0,
        "latex_errors": 0,
        "undefined_refs": 0,
        "undefined_cites": 0,
    }


def convert_docx_to_pdf_libreoffice(
    docx_path: str,
    output_pdf: str,
    libreoffice_bin: Optional[str] = None,
    timeout_sec: int = 180,
) -> Dict[str, Any]:
    """Convert a generated `.docx` directly to PDF via headless LibreOffice for exact 1:1 parity."""
    lo_bin = libreoffice_bin or discover_tex_engines().get("libreoffice")
    res: Dict[str, Any] = {
        "passed": False,
        "pdf_path": os.path.abspath(output_pdf),
        "pages": 0,
        "engine": "docx-exact",
        "pdf_engine_used": "docx-exact",
        "returncode": -1,
        "latex_errors": 0,
        "undefined_refs": 0,
        "undefined_cites": 0,
        "command": [],
    }
    if not lo_bin or not os.path.isfile(docx_path):
        res["error"] = "LibreOffice headless binary not available or DOCX missing."
        return res

    with tempfile.TemporaryDirectory(prefix="multiwriter_lo_") as lo_tmp:
        lo_profile = os.path.join(lo_tmp, "profile")
        lo_out = os.path.join(lo_tmp, "out")
        os.makedirs(lo_profile, exist_ok=True)
        os.makedirs(lo_out, exist_ok=True)
        profile_uri = "file:///" + os.path.abspath(lo_profile).replace("\\", "/").lstrip("/")

        cmd = [
            lo_bin,
            "--headless",
            "--norestore",
            "--nolockcheck",
            f"-env:UserInstallation={profile_uri}",
            "--convert-to",
            "pdf",
            "--outdir",
            lo_out,
            os.path.abspath(docx_path),
        ]
        res["command"] = cmd
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout_sec,
            )
            res["returncode"] = proc.returncode
        except Exception as exc:
            res["error"] = f"LibreOffice headless conversion failed: {exc}"
            return res

        expected_pdf = os.path.join(lo_out, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
        if proc.returncode == 0 and os.path.isfile(expected_pdf) and os.path.getsize(expected_pdf) > 200:
            os.makedirs(os.path.dirname(os.path.abspath(output_pdf)), exist_ok=True)
            shutil.copy2(expected_pdf, output_pdf)
            try:
                from pypdf import PdfReader
                res["pages"] = len(PdfReader(output_pdf).pages)
            except Exception:
                pass
            res["passed"] = True
        else:
            res["error"] = f"LibreOffice exited with code {proc.returncode}"
    return res


def _strip_untrusted_latexmkrc(root_dir: str) -> List[str]:
    """Remove `latexmkrc`/`.latexmkrc` files inside temporary extracted build directories."""
    stripped: List[str] = []
    for dirpath, _, filenames in os.walk(root_dir):
        for fn in filenames:
            if fn.lower() in ("latexmkrc", ".latexmkrc"):
                full_p = os.path.join(dirpath, fn)
                try:
                    os.remove(full_p)
                    stripped.append(os.path.relpath(full_p, root_dir))
                except OSError:
                    pass
    return stripped


def _build_latexmk_cmd(latexmk_bin: str, tex_name: str, allow_trusted_rc: bool = False) -> List[str]:
    """Build hardened `latexmk` command with `-norc`, `-no-shell-escape`, and `--` forwarded to pdflatex."""
    _validate_safe_tex_filename(tex_name)
    safe_tex = tex_name if tex_name.startswith("./") else f"./{tex_name}"
    cmd = [latexmk_bin]
    if not allow_trusted_rc:
        cmd.append("-norc")
    cmd.extend([
        "-pdf",
        "-no-shell-escape",
        "-interaction=nonstopmode",
        "-file-line-error",
        "-pdflatex=pdflatex -no-shell-escape %O -- %S",
        safe_tex,
    ])
    return cmd


def _build_pdflatex_cmd(pdflatex_bin: str, tex_name: str) -> List[str]:
    """Build hardened `pdflatex` command with `-no-shell-escape` and `--` before `tex_name`."""
    _validate_safe_tex_filename(tex_name)
    safe_tex = tex_name if tex_name.startswith("./") else f"./{tex_name}"
    return [
        pdflatex_bin,
        "-no-shell-escape",
        "-interaction=nonstopmode",
        "-file-line-error",
        "--",
        safe_tex,
    ]


def _run_nomencl_makeindex(
    makeindex_bin: Optional[str],
    tex_dir: str,
    stem: str,
    env: Dict[str, str],
    timeout_sec: int,
) -> bool:
    """Run `makeindex` with `nomencl.ist` when a `.nlo` nomenclature file exists.

    Under paranoid `openin_any=p`, `makeindex` blocks absolute paths and dot-directories
    like `.texmf/nomencl.ist`, so any bundled `.texmf/nomencl.ist` is staged into the
    temporary build cwd as `nomencl.ist` and referenced by plain filename.
    """
    if not makeindex_bin:
        return False
    nlo_path = os.path.join(tex_dir, f"{stem}.nlo")
    if not os.path.isfile(nlo_path):
        return False

    local_ist = os.path.join(tex_dir, "nomencl.ist")
    texmf_ist = os.path.join(tex_dir, ".texmf", "nomencl.ist")
    if not os.path.isfile(local_ist) and os.path.isfile(texmf_ist):
        try:
            shutil.copy2(texmf_ist, local_ist)
        except OSError:
            pass

    idx_cmd = [makeindex_bin, "-s", "nomencl.ist", "-o", f"{stem}.nls", f"{stem}.nlo"]
    proc = subprocess.run(
        idx_cmd,
        cwd=tex_dir,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout_sec,
    )
    return proc.returncode == 0 and os.path.isfile(os.path.join(tex_dir, f"{stem}.nls"))


def count_latex_log_errors(log_txt: str) -> int:
    """Count both traditional `^! ` and `-file-line-error` (`file:line: msg`) LaTeX errors,
    excluding warnings, info notices, and overfull/underfull box diagnostics.
    """
    if not log_txt:
        return 0
    errors = 0
    for line in log_txt.splitlines():
        if line.startswith("! "):
            errors += 1
            continue
        m = _FILE_LINE_ERROR_RE.match(line)
        if m:
            msg = m.group(3).strip()
            if msg and not _NON_ERROR_MSG_RE.match(msg):
                errors += 1
    return errors


def _render_via_docx_fallback(
    source_path: str,
    output_pdf: str,
    build_root: str,
    mode: str,
    engines: Dict[str, Any],
    docx_path: Optional[str] = None,
    layout: Optional[Dict[str, Any]] = None,
    timeout_sec: int = 300,
) -> Dict[str, Any]:
    """Produce a 1:1 parity PDF from DOCX via LibreOffice (`docx-exact`) or pure-Python (`builtin`)."""
    eff_docx = docx_path
    eff_layout = layout
    if not eff_docx or not os.path.isfile(eff_docx):
        tmp_docx = os.path.join(build_root, "_fallback_parity.docx")
        docx_res = compile_overleaf_docx(source_path, tmp_docx)
        eff_docx = docx_res["docx_path"]
        eff_layout = eff_layout or docx_res.get("layout_geometry")

    if mode == "docx-exact" and engines.get("libreoffice"):
        lo_res = convert_docx_to_pdf_libreoffice(
            eff_docx,
            output_pdf,
            libreoffice_bin=engines["libreoffice"],
            timeout_sec=timeout_sec,
        )
        if lo_res.get("passed"):
            lo_res["source"] = os.path.abspath(source_path)
            lo_res["aux_path"] = None
            lo_res["log_path"] = None
            lo_res["stripped_rc_files"] = []
            lo_res["layout_geometry"] = eff_layout
            return lo_res

    bi_res = render_docx_to_builtin_pdf(eff_docx, output_pdf, layout=eff_layout)
    bi_res["source"] = os.path.abspath(source_path)
    bi_res["aux_path"] = None
    bi_res["log_path"] = None
    bi_res["stripped_rc_files"] = []
    bi_res["command"] = []
    bi_res["layout_geometry"] = eff_layout
    return bi_res


def compile_overleaf_pdf(
    source_path: str,
    output_pdf: str,
    work_dir: Optional[str] = None,
    timeout_sec: int = 300,
    allow_trusted_rc: bool = False,
    pdf_engine: str = "auto",
    docx_path: Optional[str] = None,
    layout: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compile an Overleaf .zip / directory / .tex into PDF via hardened TeX, Tectonic, docx-exact, or builtin.

    Supported `pdf_engine` modes:
      - `"auto"` (default): tries native TeX (`latexmk`/`pdflatex`/`xelatex`/`lualatex`/`tectonic`) first;
        if NO TeX engine is installed, seamlessly falls back to `"docx-exact"` (headless LibreOffice) and
        then `"builtin"` (pure-Python multi-page PDF-1.4 writer) so compilation never dead-ends!
      - `"latex"`: requires a native LaTeX engine (`latexmk`/`pdflatex`/`xelatex`/`lualatex`).
      - `"tectonic"`: requires bundled or PATH `tectonic`.
      - `"docx-exact"`: renders directly from `.docx` via headless LibreOffice (or built-in fallback) for 1:1 parity.
      - `"builtin"`: renders directly via the pure-Python multi-page PDF-1.4 writer (zero external binaries).

    Security defaults:
      - `allow_trusted_rc=False`: strips `latexmkrc`/`.latexmkrc` inside temporary build dirs and passes `-norc`.
      - Always passes `-no-shell-escape` and `--` before TeX filenames (`pdflatex` / `-pdflatex` template).
      - Always sets `openin_any=p` and `openout_any=p` in subprocess env.
      - Automatically invokes `makeindex -s nomencl.ist` when `.nlo` is produced without `.latexmkrc`.
    """
    req_engine = (pdf_engine or "auto").strip().lower()
    if req_engine not in _VALID_PDF_ENGINES:
        raise ValueError(f"Unsupported pdf_engine {pdf_engine!r}. Choose from {_VALID_PDF_ENGINES}.")

    result: Dict[str, Any] = {
        "source": os.path.abspath(source_path),
        "pdf_path": os.path.abspath(output_pdf),
        "aux_path": None,
        "passed": False,
        "engine": None,
        "pdf_engine_used": None,
        "pdf_engine_requested": req_engine,
        "returncode": -1,
        "latex_errors": 0,
        "undefined_refs": 0,
        "undefined_cites": 0,
        "pages": 0,
        "log_path": None,
        "stripped_rc_files": [],
        "command": [],
    }

    own_tmp: Optional[tempfile.TemporaryDirectory] = None
    if work_dir:
        build_root = os.path.abspath(work_dir)
        os.makedirs(build_root, exist_ok=True)
    else:
        own_tmp = tempfile.TemporaryDirectory(prefix="multiwriter_pdf_build_")
        build_root = own_tmp.name

    try:
        engines = discover_tex_engines()

        # Direct DOCX-exact or Builtin modes bypass TeX altogether
        if req_engine in ("docx-exact", "builtin"):
            fb = _render_via_docx_fallback(
                source_path,
                output_pdf,
                build_root,
                mode=req_engine,
                engines=engines,
                docx_path=docx_path,
                layout=layout,
                timeout_sec=timeout_sec,
            )
            fb["pdf_engine_requested"] = req_engine
            return fb

        # Auto mode with ZERO native TeX installed -> seamless docx-exact -> builtin fallback
        if req_engine == "auto" and not engines["has_native_tex"]:
            fb_mode = "docx-exact" if engines["has_libreoffice"] else "builtin"
            fb = _render_via_docx_fallback(
                source_path,
                output_pdf,
                build_root,
                mode=fb_mode,
                engines=engines,
                docx_path=docx_path,
                layout=layout,
                timeout_sec=timeout_sec,
            )
            fb["pdf_engine_requested"] = req_engine
            return fb

        if os.path.isfile(source_path) and source_path.lower().endswith(".zip"):
            proj_dir = safe_extract_zip(source_path, build_root)
            main_tex = find_main_tex(proj_dir)
        elif os.path.isdir(source_path):
            proj_dir = os.path.join(build_root, "src")
            if os.path.exists(proj_dir):
                shutil.rmtree(proj_dir)
            shutil.copytree(source_path, proj_dir)
            main_tex = find_main_tex(proj_dir)
        else:
            proj_dir = os.path.join(build_root, "src")
            os.makedirs(proj_dir, exist_ok=True)
            shutil.copy2(source_path, os.path.join(proj_dir, os.path.basename(source_path)))
            main_tex = os.path.join(proj_dir, os.path.basename(source_path))

        if not allow_trusted_rc:
            result["stripped_rc_files"] = _strip_untrusted_latexmkrc(proj_dir)

        tex_dir = os.path.dirname(main_tex)
        tex_name = os.path.basename(main_tex)
        _validate_safe_tex_filename(tex_name)
        stem = os.path.splitext(tex_name)[0]
        env = _build_tex_env(tex_dir)

        latexmk_bin = engines.get("latexmk")
        pdflatex_bin = engines.get("pdflatex")
        xelatex_bin = engines.get("xelatex")
        lualatex_bin = engines.get("lualatex")
        tectonic_bin = engines.get("tectonic")
        biber_bin = engines.get("biber")
        makeindex_bin = engines.get("makeindex")

        # Select native TeX driver according to requested mode
        if req_engine == "tectonic" or (req_engine == "auto" and not (latexmk_bin or pdflatex_bin or xelatex_bin or lualatex_bin) and tectonic_bin):
            if not tectonic_bin:
                result["error"] = "Tectonic engine was requested but is not installed (checked bundled tex_bundle and PATH)."
                return result
            result["engine"] = "tectonic"
            result["pdf_engine_used"] = "tectonic"
            cmd = [tectonic_bin, "--keep-logs", "--outdir", tex_dir, os.path.join(tex_dir, tex_name)]
            result["command"] = cmd
            proc = subprocess.run(cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            result["returncode"] = proc.returncode
        elif latexmk_bin:
            result["engine"] = "latexmk"
            result["pdf_engine_used"] = "latexmk"
            cmd = _build_latexmk_cmd(latexmk_bin, tex_name, allow_trusted_rc=allow_trusted_rc)
            result["command"] = cmd
            proc = subprocess.run(cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)

            # Automatic nomencl.ist fallback when .latexmkrc is disabled/absent
            nlo_path = os.path.join(tex_dir, f"{stem}.nlo")
            nls_path = os.path.join(tex_dir, f"{stem}.nls")
            needs_nomencl = os.path.isfile(nlo_path) and (
                not os.path.isfile(nls_path) or os.path.getmtime(nlo_path) > os.path.getmtime(nls_path)
            )
            if needs_nomencl and _run_nomencl_makeindex(makeindex_bin, tex_dir, stem, env, timeout_sec):
                # Force latexmk rerun (-g) because newly generated .nls was absent from pass-1 .fls
                rerun_cmd = cmd[:-1] + ["-g", cmd[-1]]
                proc = subprocess.run(rerun_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)

            result["returncode"] = proc.returncode
        elif pdflatex_bin or xelatex_bin or lualatex_bin:
            driver_name, driver_bin = (
                ("pdflatex", pdflatex_bin)
                if pdflatex_bin
                else (("xelatex", xelatex_bin) if xelatex_bin else ("lualatex", lualatex_bin))
            )
            result["engine"] = driver_name
            result["pdf_engine_used"] = driver_name
            base_cmd = _build_pdflatex_cmd(driver_bin, tex_name)
            result["command"] = base_cmd
            proc = subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            if biber_bin and os.path.isfile(os.path.join(tex_dir, f"{stem}.bcf")):
                subprocess.run([biber_bin, "--", stem], cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            _run_nomencl_makeindex(makeindex_bin, tex_dir, stem, env, timeout_sec)
            subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            proc = subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            result["returncode"] = proc.returncode
        else:
            result["error"] = "No native LaTeX engine (latexmk/pdflatex/xelatex/lualatex) is installed on PATH."
            return result

        built_pdf = os.path.join(tex_dir, f"{stem}.pdf")
        built_log = os.path.join(tex_dir, f"{stem}.log")
        built_aux = os.path.join(tex_dir, f"{stem}.aux")

        if os.path.isfile(built_log):
            with open(built_log, "r", encoding="utf-8", errors="ignore") as fh:
                log_txt = fh.read()
            result["latex_errors"] = count_latex_log_errors(log_txt)
            result["undefined_refs"] = len(re.findall(r"Reference `[^']+' on page .* undefined", log_txt))
            result["undefined_cites"] = len(re.findall(r"Citation '[^']+' on page .* undefined", log_txt))
            if work_dir:
                result["log_path"] = built_log

        if os.path.isfile(built_pdf) and os.path.getsize(built_pdf) > 1000:
            os.makedirs(os.path.dirname(os.path.abspath(output_pdf)), exist_ok=True)
            shutil.copy2(built_pdf, output_pdf)
            try:
                from pypdf import PdfReader
                result["pages"] = len(PdfReader(output_pdf).pages)
            except Exception:
                pass
            if work_dir and os.path.isfile(built_aux):
                result["aux_path"] = built_aux
            result["passed"] = (result["returncode"] == 0 and result["latex_errors"] == 0)

        return result
    finally:
        if own_tmp is not None:
            own_tmp.cleanup()


def compile_tex_to_pdf(
    source_path: str,
    output_pdf: str,
    work_dir: Optional[str] = None,
    timeout_sec: int = 300,
    allow_trusted_rc: bool = False,
    pdf_engine: str = "auto",
    docx_path: Optional[str] = None,
    layout: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compile a LaTeX `.tex` file, project directory, or Overleaf `.zip` to PDF with `pdf_engine` selection."""
    return compile_overleaf_pdf(
        source_path=source_path,
        output_pdf=output_pdf,
        work_dir=work_dir,
        timeout_sec=timeout_sec,
        allow_trusted_rc=allow_trusted_rc,
        pdf_engine=pdf_engine,
        docx_path=docx_path,
        layout=layout,
    )


def _extract_printbib_title(options: str, default: str = "References") -> str:
    m = re.search(r"title\s*=\s*\{([^}]+)\}", options or "")
    if m:
        return m.group(1).strip()
    m2 = re.search(r"title\s*=\s*([^,\]]+)", options or "")
    if m2:
        return m2.group(1).strip()
    return default


def compile_overleaf_docx(
    source_path: str,
    output_docx: str,
    aux_path: Optional[str] = None,
    extra_bib: Optional[str] = None,
    title_override: Optional[str] = None,
    render_dpi: int = 300,
) -> Dict[str, Any]:
    """Compile an Overleaf .zip, modular LaTeX directory, or standalone .tex into native .docx."""
    project: OverleafProject = load_overleaf_project(
        source_path=source_path,
        aux_path=aux_path,
        extra_bib=extra_bib,
    )

    expanded_preamble = expand_tex_inputs(
        project.preamble,
        os.path.dirname(project.main_tex),
        project.root_dir,
    )
    full_for_layout = f"{expanded_preamble}\n\\begin{{document}}\n{project.expanded_body}\n\\end{{document}}"
    layout_geometry = extract_document_layout(full_for_layout)
    user_macros = extract_user_macros(expanded_preamble + "\n" + project.expanded_body)
    expanded_body = (
        expand_user_macros(project.expanded_body, max_depth=8, macros=user_macros)
        if user_macros
        else project.expanded_body
    )
    tikz_preamble_extras = extract_tikz_preamble_extras(expanded_preamble)

    builder = DocxBuilder(
        title=title_override or project.title,
        project_root=project.root_dir,
        graphics_extensions=project.graphics_extensions,
        graphics_paths=project.graphics_paths,
        render_dpi=render_dpi,
        layout=layout_geometry,
        tikz_preamble_extras=tikz_preamble_extras,
    )

    try:
        elements = parse_latex_document(expanded_body)
        chapter_based = is_chapter_based_documentclass(project.documentclass, expanded_body)

        bib_db = project.bib_db
        label_map = dict(project.label_map)
        nameref_map = dict(project.nameref_map)
        if user_macros:
            nameref_map = {
                k: expand_user_macros(v, max_depth=8, macros=user_macros) for k, v in nameref_map.items()
            }

        all_cited_keys: List[str] = []
        segment_cited_keys: Optional[List[str]] = None

        is_appendix = False
        ch_idx = 0
        app_idx = 0
        sec_idx = 0
        ssec_idx = 0
        sssec_idx = 0
        fig_idx = 0
        tab_idx = 0
        eq_idx = 0

        def _cur_ch_str() -> str:
            if is_appendix and chapter_based:
                return chr(ord("A") + max(0, app_idx - 1))
            return str(ch_idx) if ch_idx > 0 else ""

        def _record_and_get_keys() -> List[str]:
            return []

        def _merge_cited(step_keys: List[str]) -> None:
            for k in step_keys:
                if k not in all_cited_keys:
                    all_cited_keys.append(k)
                if segment_cited_keys is not None and k not in segment_cited_keys:
                    segment_cited_keys.append(k)

        stats = {
            "elements_parsed": len(elements),
            "headings": 0,
            "tables": 0,
            "figures": 0,
            "tikz_diagrams": 0,
            "equations": 0,
            "omml_equations": 0,
            "callouts": 0,
            "code_blocks": 0,
            "lists": 0,
            "nomenclature_entries": len(project.nomenclature_entries),
            "unique_citations": 0,
            "bib_entries_loaded": len(bib_db),
            "labels_resolved": len(label_map),
            "user_macros_expanded": len(user_macros),
        }

        for el in elements:
            t = el["type"]
            c = el.get("content", "")
            step_keys = _record_and_get_keys()

            if t == "titlepage":
                builder.add_titlepage(c, bib_db=bib_db, cited_keys=step_keys, label_map=label_map, nameref_map=nameref_map)
                _merge_cited(step_keys)

            elif t == "appendix":
                is_appendix = True
                app_idx = 0
                sec_idx = ssec_idx = sssec_idx = 0

            elif t == "refsegment_start":
                segment_cited_keys = []

            elif t == "refsegment_end":
                segment_cited_keys = None

            elif t == "landscape_start":
                builder.start_landscape()

            elif t == "landscape_end":
                builder.end_landscape()

            elif t == "pagebreak":
                builder.add_page_break()

            elif t == "setcounter":
                cnt = el.get("counter")
                val = int(el.get("value", 0))
                if cnt == "figure":
                    fig_idx = val
                elif cnt == "table":
                    tab_idx = val
                elif cnt == "equation":
                    eq_idx = val

            elif t == "tableofcontents":
                builder.add_toc_section("Table of Contents", project.toc_entries)

            elif t == "listoffigures":
                if project.lof_entries:
                    builder.add_toc_section("List of Figures", project.lof_entries)

            elif t == "listoftables":
                if project.lot_entries:
                    builder.add_toc_section("List of Tables", project.lot_entries)

            elif t == "printnomenclature":
                builder.add_nomenclature_table(
                    project.nomenclature_entries,
                    title=project.nomname,
                    bib_db=bib_db,
                    cited_keys=step_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                )
                _merge_cited(step_keys)

            elif t == "printbibliography":
                opts = el.get("options", "")
                bib_title = _extract_printbib_title(opts, default="References")
                is_seg = (
                    ("segment=" in opts and "segment=0" not in opts)
                    or (
                        segment_cited_keys is not None
                        and not re.search(r"\b(?:consolidated|complete|full)\b", bib_title, re.IGNORECASE)
                    )
                )
                if is_seg and segment_cited_keys is not None:
                    builder.add_bibliography_section(
                        segment_cited_keys,
                        bib_db,
                        title=bib_title,
                        level=2 if chapter_based else 1,
                    )
                else:
                    builder.add_bibliography_section(all_cited_keys, bib_db, title=bib_title, level=1)

            elif t == "heading":
                cmd = el.get("command", "section")
                starred = bool(el.get("starred", False))
                raw_title = el.get("title", "")
                heading_labels = el.get("labels", [])
                prefix = ""
                lvl = 1

                if cmd == "chapter":
                    lvl = 1
                    if not starred:
                        if is_appendix:
                            app_idx += 1
                            prefix = f"Appendix {_cur_ch_str()}: "
                        else:
                            ch_idx += 1
                            prefix = f"Chapter {_cur_ch_str()}: "
                        sec_idx = ssec_idx = sssec_idx = 0
                        fig_idx = tab_idx = eq_idx = 0
                elif cmd == "section":
                    lvl = 2 if chapter_based else 1
                    if not starred:
                        sec_idx += 1
                        ssec_idx = sssec_idx = 0
                        ch_s = _cur_ch_str()
                        if not chapter_based and is_appendix:
                            sec_lbl = chr(ord("A") + max(0, sec_idx - 1))
                            prefix = f"{sec_lbl}   "
                        else:
                            prefix = f"{ch_s}.{sec_idx}   " if ch_s else f"{sec_idx}   "
                elif cmd == "subsection":
                    lvl = 3 if chapter_based else 2
                    if not starred:
                        ssec_idx += 1
                        sssec_idx = 0
                        ch_s = _cur_ch_str()
                        sec_pfx = chr(ord("A") + max(0, sec_idx - 1)) if (not chapter_based and is_appendix) else str(sec_idx)
                        prefix = f"{ch_s}.{sec_idx}.{ssec_idx}   " if ch_s else f"{sec_pfx}.{ssec_idx}   "
                elif cmd == "subsubsection":
                    lvl = 4 if chapter_based else 3
                    if not starred:
                        sssec_idx += 1
                        ch_s = _cur_ch_str()
                        sec_pfx = chr(ord("A") + max(0, sec_idx - 1)) if (not chapter_based and is_appendix) else str(sec_idx)
                        prefix = (
                            f"{ch_s}.{sec_idx}.{ssec_idx}.{sssec_idx}   "
                            if ch_s
                            else f"{sec_pfx}.{ssec_idx}.{sssec_idx}   "
                        )
                elif cmd == "paragraph":
                    lvl = 4

                builder.add_heading(
                    raw_title,
                    level=lvl,
                    bib_db=bib_db,
                    cited_keys=step_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    prefix=prefix,
                    labels=heading_labels,
                    page_break_before=(cmd == "chapter" and bool(layout_geometry.get("chapter_page_break"))),
                )
                stats["headings"] += 1
                _merge_cited(step_keys)

            elif t == "tikz":
                tb_obj = el.get("tikz_block")
                if not isinstance(tb_obj, TikzBlock):
                    tb_obj = TikzBlock(env=el.get("env", "tikzpicture"), code=c)
                fig_num = None
                if el.get("is_figure"):
                    fig_idx += 1
                    ch_s = _cur_ch_str()
                    fallback_num = f"{ch_s}.{fig_idx}" if ch_s else str(fig_idx)
                    fig_num = next((label_map[lb] for lb in tb_obj.labels if lb in label_map), fallback_num)
                builder.add_tikz_diagram(
                    tb_obj,
                    fig_num=fig_num,
                    bib_db=bib_db,
                    cited_keys=step_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    labels=tb_obj.labels,
                )
                stats["tikz_diagrams"] += 1
                stats["figures"] += 1
                _merge_cited(step_keys)

            elif t == "figure":
                parent_fig_body = strip_nested_subfloats(c)
                fig_lbls = [m.group(1).strip() for m in re.finditer(r"\\label\{([^}]+)\}", parent_fig_body)]
                fig_idx += 1
                ch_s = _cur_ch_str()
                fallback_num = f"{ch_s}.{fig_idx}" if ch_s else str(fig_idx)
                fig_num = next((label_map[lb] for lb in fig_lbls if lb in label_map), fallback_num)
                builder.add_latex_figure(
                    c,
                    fig_num=fig_num,
                    bib_db=bib_db,
                    cited_keys=step_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    labels=fig_lbls,
                )
                stats["figures"] += 1
                _merge_cited(step_keys)

            elif t == "table":
                tb = parse_latex_table_block_rich(
                    c,
                    bib_db=bib_db,
                    cited_keys=step_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                )
                is_standalone = bool(el.get("standalone_tabular", False))
                tab_num = None
                if not is_standalone:
                    tab_idx += 1
                    ch_s = _cur_ch_str()
                    fallback_num = f"{ch_s}.{tab_idx}" if ch_s else str(tab_idx)
                    tab_num = next((label_map[lb] for lb in tb.labels if lb in label_map), fallback_num)

                builder.add_table(
                    tb.caption if tb.caption else None,
                    tb.rows,
                    bib_db=bib_db,
                    cited_keys=step_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    footnotes=tb.footnotes,
                    tab_num=tab_num if (tb.raw_caption or tb.caption) else None,
                    raw_caption=tb.raw_caption if tb.raw_caption else None,
                    force_landscape=tb.is_landscape,
                    labels=tb.labels,
                )
                if tb.rows:
                    stats["tables"] += 1
                _merge_cited(step_keys)

            elif t == "equation":
                starred = bool(el.get("starred", False))
                eq_lbls = [m.group(1).strip() for m in re.finditer(r"\\label\{([^}]+)\}", c)]
                eq_num = None
                is_subeq = r"\begin{subequations}" in c
                if not starred:
                    eq_idx += 1
                    ch_s = _cur_ch_str()
                    fallback_num = f"{ch_s}.{eq_idx}" if ch_s else str(eq_idx)
                    if is_subeq:
                        m_outer = re.search(r"^\s*\\begin\{subequations\}\s*\\label\{([^}]+)\}", c)
                        outer_lbl = m_outer.group(1).strip() if m_outer else None
                        if outer_lbl and outer_lbl in label_map:
                            eq_num = label_map[outer_lbl]
                        else:
                            first_mapped = next((label_map[lb] for lb in eq_lbls if lb in label_map), None)
                            if first_mapped:
                                eq_num = re.sub(r"[a-z]+$", "", first_mapped) or fallback_num
                            else:
                                eq_num = fallback_num
                    else:
                        eq_num = next((label_map[lb] for lb in eq_lbls if lb in label_map), fallback_num)
                builder.add_equation(c, eq_num=eq_num, label_map=label_map, labels=eq_lbls)
                stats["equations"] += 1

            elif t == "callout_box":
                builder.add_callout_box(
                    c,
                    bib_db=bib_db,
                    cited_keys=step_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                )
                stats["callouts"] += 1
                _merge_cited(step_keys)

            elif t == "code_block":
                builder.add_code_block(c)
                stats["code_blocks"] += 1

            elif t == "list":
                builder.add_latex_list(
                    c,
                    list_type=el.get("list_type", "itemize"),
                    bib_db=bib_db,
                    cited_keys=step_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                )
                stats["lists"] += 1
                _merge_cited(step_keys)

            elif t == "includepdf":
                pdf_rel = el.get("path", "")
                img_p = builder.resolve_figure_path(pdf_rel, el.get("options", ""))
                if img_p:
                    builder.add_image(img_p, caption=os.path.basename(pdf_rel))
                    stats["figures"] += 1

            elif t == "text":
                cleaned_chunk = re.sub(r"\\(?:begin|end)\{(?:center|flushright|flushleft|minipage)\}(?:\[[^\]]*\])?(?:\{[^}]*\})?", "", c)
                for para in re.split(r"\n\s*\n", cleaned_chunk):
                    para = para.strip()
                    if not para:
                        continue
                    inc_m = re.search(r"\\includegraphics(?:\[([^\]]*)\])?\{([^}]+)\}", para)
                    if inc_m:
                        img_p = builder.resolve_figure_path(inc_m.group(2).strip(), inc_m.group(1) or "")
                        if img_p:
                            builder.add_image(img_p)
                            stats["figures"] += 1
                        para = (para[: inc_m.start()] + " " + para[inc_m.end() :]).strip()
                    if para:
                        builder.add_paragraph(
                            para,
                            bib_db=bib_db,
                            cited_keys=step_keys,
                            label_map=label_map,
                            nameref_map=nameref_map,
                        )
                        _merge_cited(step_keys)

        stats["omml_equations"] = builder.omml_equations_rendered
        stats["embedded_images"] = len(builder.images)
        stats["unique_citations"] = len(all_cited_keys)

        builder.save(output_docx)
        return {
            "passed": True,
            "docx_path": os.path.abspath(output_docx),
            "title": project.title,
            "documentclass": project.documentclass,
            "layout_geometry": layout_geometry,
            "stats": stats,
        }
    finally:
        builder.cleanup()
        project.cleanup()


def dual_compile_and_certify(
    source_path: str,
    output_dir: str,
    stem: Optional[str] = None,
    render_dpi: int = 300,
    timeout_sec: int = 300,
    allow_trusted_rc: bool = False,
    pdf_engine: str = "auto",
) -> Dict[str, Any]:
    """Compile a single Overleaf .zip / LaTeX project into BOTH PDF and DOCX and certify parity."""
    req_engine = (pdf_engine or "auto").strip().lower()
    if req_engine not in _VALID_PDF_ENGINES:
        raise ValueError(f"Unsupported pdf_engine {pdf_engine!r}. Choose from {_VALID_PDF_ENGINES}.")

    os.makedirs(output_dir, exist_ok=True)
    out_stem = stem or os.path.splitext(os.path.basename(source_path))[0]
    pdf_out = os.path.join(output_dir, f"{out_stem}.pdf")
    docx_out = os.path.join(output_dir, f"{out_stem}.docx")
    report_json = os.path.join(output_dir, f"{out_stem}_parity_report.json")

    engines = discover_tex_engines()
    # Build DOCX first when rendering PDF from DOCX (LibreOffice/builtin); otherwise run TeX first
    # so the generated .aux file feeds exact equation/figure/table numbers into DocxBuilder
    docx_first = req_engine in ("docx-exact", "builtin") or (
        req_engine == "auto" and not engines["has_native_tex"]
    )

    with tempfile.TemporaryDirectory(prefix="multiwriter_dual_") as build_tmp:
        if docx_first:
            docx_res = compile_overleaf_docx(
                source_path,
                docx_out,
                render_dpi=render_dpi,
            )
            pdf_res = compile_overleaf_pdf(
                source_path,
                pdf_out,
                work_dir=build_tmp,
                timeout_sec=timeout_sec,
                allow_trusted_rc=allow_trusted_rc,
                pdf_engine=req_engine,
                docx_path=docx_out,
                layout=docx_res.get("layout_geometry"),
            )
        else:
            pdf_res = compile_overleaf_pdf(
                source_path,
                pdf_out,
                work_dir=build_tmp,
                timeout_sec=timeout_sec,
                allow_trusted_rc=allow_trusted_rc,
                pdf_engine=req_engine,
            )
            docx_res = compile_overleaf_docx(
                source_path,
                docx_out,
                aux_path=pdf_res.get("aux_path"),
                render_dpi=render_dpi,
            )

    pdf_engine_used = pdf_res.get("pdf_engine_used") or pdf_res.get("engine")
    layout_geometry = docx_res.get("layout_geometry") or pdf_res.get("layout_geometry")

    openxml_res = audit_openxml_compliance(docx_out)
    parity_res = (
        audit_pdf_docx_parity(
            pdf_out,
            docx_out,
            pdf_engine_used=pdf_engine_used,
            layout_geometry=layout_geometry,
        )
        if pdf_res.get("passed")
        else {
            "passed": False,
            "pdf_engine_used": pdf_engine_used,
            "layout_geometry": layout_geometry,
            "findings": ["PDF compilation failed"],
        }
    )

    summary = {
        "source": os.path.abspath(source_path),
        "output_dir": os.path.abspath(output_dir),
        "pdf_engine_requested": req_engine,
        "pdf_engine_used": pdf_engine_used,
        "layout_geometry": layout_geometry,
        "pdf_compile": pdf_res,
        "docx_build": docx_res,
        "openxml_audit": openxml_res,
        "parity_audit": parity_res,
        "certified": bool(
            pdf_res.get("passed")
            and docx_res.get("passed")
            and openxml_res.get("passed")
            and parity_res.get("passed")
        ),
    }

    with open(report_json, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    summary["report_json"] = report_json
    return summary
