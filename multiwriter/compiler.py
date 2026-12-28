"""
Multi-Writer — TeXAtelier & CodexPage: Dual-Engine PDF <-> `.docx` Compiler
==============================================================================
Module:       multiwriter.compiler
Layer:        Dual-Engine Compiler — Orchestrator
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`subprocess`, `zipfile`, `xml.etree`, `tempfile`);
              `multiwriter.{parser,docx_engine,auditor}`

Purpose:
    Orchestrates end-to-end compilation from a single `.zip` archive, modular
    LaTeX directory, or `.tex` entrypoint into BOTH a typeset PDF (local TeX,
    bundled Tectonic, `soffice` DOCX-exact, or zero-TeX pure-Python PDF-1.4
    fallback) and a native ISO/IEC 29500 `.docx`, sharing `.aux` numbering and
    certifying cross-modal parity.

Security & Rootless Invariants:
    - Hardens every TeX subprocess with `shell=False`, `-no-shell-escape`,
      paranoid `openin_any=p`/`openout_any=p`, and strict filename validation.
    - Respects empty `PATH=""` during discovery so bare-PC workstations fall
      back deterministically to `docx-exact` or pure-Python `builtin` PDF.

Key Exports:
    - `discover_tex_engines`, `render_docx_to_builtin_pdf`,
      `convert_docx_to_pdf_libreoffice`, `count_latex_log_errors`,
      `compile_overleaf_pdf`, `compile_tex_to_pdf`, `compile_overleaf_docx`,
      `dual_compile_and_certify`
"""

import glob
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Set, Tuple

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
    _strip_xml_illegal_chars,
    clean_plain_text,
    expand_user_macros,
    extract_document_layout,
    extract_latex_caption,
    extract_latex_short_caption,
    extract_user_macros,
    has_explicit_short_caption,
    parse_latex_document,
    parse_latex_table_block_rich,
    strip_nested_subfloats,
)
from multiwriter.parser.bib_resolver import extract_balanced_arg
from multiwriter.parser.tikz_renderer import extract_tikz_preamble_extras
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.docx_engine.omml_converter import extract_equation_tag
from multiwriter.docx_engine.svg_vector import prepare_svg_assets_for_latex
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
    _logger = get_logger("multiwriter.compiler")
except Exception:
    _logger = logging.getLogger("multiwriter.compiler")

    def log_suppressed(logger, context, exc, *, level=logging.DEBUG):
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)


_VALID_PDF_ENGINES = ("auto", "latex", "tectonic", "docx-exact", "builtin")


_STAGE_SKIP_DIRS = frozenset({
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "__MACOSX",
    ".venv",
    "venv",
    "node_modules",
    ".mypy_cache",
    ".pytest_cache",
    ".tox",
})

# Keep local .texmf trees supported by _build_tex_env while skipping other dot-dirs.
_STAGE_ALLOWED_DOT_DIRS = frozenset({".texmf"})

# Allow .latexmkrc into staging so _strip_untrusted_latexmkrc remains the single
# authority for allow_trusted_rc enforcement and stripped_rc_files reporting.
_STAGE_ALLOWED_DOT_FILES = frozenset({".latexmkrc"})

# Always-stale LaTeX build intermediates and exported outputs skipped during staging.
_STAGE_STALE_EXTENSIONS = frozenset({
    ".aux",
    ".bbl",
    ".blg",
    ".bcf",
    ".fls",
    ".fdb_latexmk",
    ".log",
    ".out",
    ".toc",
    ".lof",
    ".lot",
    ".nav",
    ".snm",
    ".vrb",
    ".idx",
    ".ilg",
    ".ind",
    ".nlo",
    ".nls",
    ".dvi",
    ".xdv",
    ".docx",
    ".synctex",
})

_STAGE_STALE_SUFFIXES = (
    ".synctex.gz",
    ".run.xml",
)

_ROOT_PDF_INCLUDE_RE = re.compile(
    r"\\(?:includegraphics|includepdf)(?:\[[^\]]*\])?\{([^}]+)\}"
)


def _is_within_root(candidate_path: str, root_dir: str) -> bool:
    """Return True iff `candidate_path` resolves (following symlinks) inside `root_dir`."""
    if not candidate_path or not root_dir or "\x00" in candidate_path:
        return False
    try:
        real_root = os.path.realpath(os.path.abspath(root_dir))
        real_cand = os.path.realpath(os.path.abspath(candidate_path))
        return os.path.commonpath([real_root, real_cand]) == real_root
    except (ValueError, OSError) as exc:
        log_suppressed(_logger, f"Path containment check failed for {candidate_path!r}", exc)
        return False


def _collect_referenced_root_pdfs(
    real_root: str,
    entry_tex: Optional[str] = None,
) -> Set[str]:
    """Return lowercased root-level PDF filenames/stems explicitly referenced via
    `\\includegraphics` or `\\includepdf` in the project's `.tex` source.
    """
    referenced: Set[str] = set()
    tex_candidates: List[str] = []
    if entry_tex and os.path.isfile(entry_tex) and _is_within_root(entry_tex, real_root):
        tex_candidates.append(os.path.realpath(os.path.abspath(entry_tex)))
    else:
        try:
            main_cand = find_main_tex(real_root)
            if _is_within_root(main_cand, real_root):
                tex_candidates.append(os.path.realpath(os.path.abspath(main_cand)))
        except (FileNotFoundError, OSError) as exc:
            log_suppressed(_logger, f"No main .tex found while scanning root PDF refs in {real_root!r}", exc)

    try:
        with os.scandir(real_root) as it:
            for ent in sorted(it, key=lambda e: e.name):
                if not ent.name.lower().endswith(".tex"):
                    continue
                real_p = os.path.realpath(ent.path)
                if (
                    real_p not in tex_candidates
                    and os.path.isfile(real_p)
                    and _is_within_root(real_p, real_root)
                ):
                    tex_candidates.append(real_p)
    except OSError as exc:
        log_suppressed(_logger, f"Failed scanning root .tex files in {real_root!r}", exc)

    for tex_p in tex_candidates:
        try:
            with open(tex_p, "r", encoding="utf-8", errors="ignore") as fh:
                raw_src = fh.read(2 * 1024 * 1024)
            expanded = expand_tex_inputs(raw_src, os.path.dirname(tex_p), real_root)
        except OSError as exc:
            log_suppressed(_logger, f"Failed reading {tex_p!r} for PDF asset scan", exc)
            continue
        for m in _ROOT_PDF_INCLUDE_RE.finditer(expanded):
            raw_arg = m.group(1).strip()
            while raw_arg.startswith("./") or raw_arg.startswith(".\\"):
                raw_arg = raw_arg[2:]
            if not raw_arg or "/" in raw_arg or "\\" in raw_arg:
                continue
            low = raw_arg.lower()
            referenced.add(low)
            if low.endswith(".pdf"):
                referenced.add(low[:-4])
            else:
                referenced.add(low + ".pdf")
    return referenced


def _stage_project_directory(
    source_dir: str,
    dest_dir: str,
    entry_tex: Optional[str] = None,
    exclude_dirs: Optional[List[str]] = None,
    exclude_files: Optional[List[str]] = None,
) -> str:
    """Stage a LaTeX project directory cleanly into `dest_dir` with strict path containment.

    Copies sibling `.tex`, `.bib`, `.cls`, `.sty`, `figures/` (including vector `.pdf` figures),
    and `.texmf/` assets while:
      - Enforcing `os.path.realpath` containment inside `source_dir` (blocking escaping symlinks
        and cyclic directory symlinks while safely dereferencing intra-project symlinks).
      - Ignoring VCS/cache directories (`.git`, `__pycache__`, etc.) and any excluded build dirs
        so nested `work_dir` paths never recurse infinitely.
      - Skipping stale build artifacts (`.aux`, `.bbl`, `.blg`, `.fls`, `.fdb_latexmk`, `.log`,
        `.out`, `.toc`, `.lof`, `.lot`, `.docx`, `.synctex.gz`, and stale root/compiled `.pdf`s).
    """
    real_root = os.path.realpath(os.path.abspath(source_dir))
    if os.path.exists(dest_dir):
        shutil.rmtree(dest_dir)
    os.makedirs(dest_dir, exist_ok=True)
    real_dest = os.path.realpath(os.path.abspath(dest_dir))

    excluded_dir_reals: Set[str] = {real_dest}
    for ex_d in (exclude_dirs or []):
        if ex_d:
            excluded_dir_reals.add(os.path.realpath(os.path.abspath(ex_d)))

    excluded_file_reals: Set[str] = set()
    for ex_f in (exclude_files or []):
        if ex_f:
            excluded_file_reals.add(os.path.realpath(os.path.abspath(ex_f)))

    referenced_root_pdfs: Optional[Set[str]] = None

    def _is_excluded_dir(real_candidate: str) -> bool:
        for ex_real in excluded_dir_reals:
            try:
                if os.path.commonpath([ex_real, real_candidate]) == ex_real:
                    return True
            except ValueError as exc:
                log_suppressed(_logger, f"Failed comparing excluded staging dir {ex_real!r}", exc)
        return False

    def _walk_stage(cur_src: str, rel_dir: str, ancestor_reals: frozenset) -> None:
        nonlocal referenced_root_pdfs
        try:
            with os.scandir(cur_src) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as exc:
            log_suppressed(_logger, f"Failed listing directory during TeX staging: {cur_src!r}", exc)
            return

        # Precompute .tex stems in this directory so compiled <stem>.pdf outputs are always skipped
        sibling_tex_stems: Set[str] = {
            os.path.splitext(e.name)[0].lower()
            for e in entries
            if e.name.lower().endswith(".tex")
        }

        for entry in entries:
            name = entry.name
            if not name or "\x00" in name:
                continue
            cand_path = entry.path

            real_entry = os.path.realpath(os.path.abspath(cand_path))
            if not _is_within_root(real_entry, real_root):
                _logger.warning(
                    "Blocked out-of-root path/symlink during TeX project staging: %r -> %r",
                    cand_path,
                    real_entry,
                )
                continue
            if not os.path.exists(real_entry):
                _logger.warning("Skipped broken symlink during TeX project staging: %r", cand_path)
                continue

            rel_path = os.path.join(rel_dir, name) if rel_dir else name

            if os.path.isdir(real_entry):
                if name in _STAGE_SKIP_DIRS or (
                    name.startswith(".") and name not in _STAGE_ALLOWED_DOT_DIRS
                ):
                    continue
                if _is_excluded_dir(real_entry):
                    continue
                if real_entry in ancestor_reals:
                    _logger.warning(
                        "Blocked cyclic directory symlink during TeX project staging: %r",
                        cand_path,
                    )
                    continue
                dest_sub = os.path.join(real_dest, rel_path)
                if not _is_within_root(dest_sub, real_dest):
                    continue
                _walk_stage(cand_path, rel_path, ancestor_reals | {real_entry})
                continue

            if not os.path.isfile(real_entry):
                continue

            low_name = name.lower()
            if name.startswith(".") and low_name not in _STAGE_ALLOWED_DOT_FILES:
                continue
            if real_entry in excluded_file_reals:
                continue
            if any(low_name.endswith(sfx) for sfx in _STAGE_STALE_SUFFIXES):
                continue

            stem_low, ext_low = os.path.splitext(low_name)
            if ext_low in _STAGE_STALE_EXTENSIONS:
                continue

            if ext_low == ".pdf":
                # Always skip compiled output PDFs matching a sibling .tex stem (e.g. paper.pdf beside paper.tex)
                if stem_low in sibling_tex_stems:
                    continue
                # At project root, skip stale/unrelated PDFs unless explicitly included as a figure/PDF asset
                if not rel_dir:
                    if referenced_root_pdfs is None:
                        referenced_root_pdfs = _collect_referenced_root_pdfs(
                            real_root, entry_tex=entry_tex
                        )
                    if low_name not in referenced_root_pdfs and stem_low not in referenced_root_pdfs:
                        continue

            dest_file = os.path.join(real_dest, rel_path)
            if not _is_within_root(dest_file, real_dest):
                continue
            try:
                os.makedirs(os.path.dirname(dest_file), exist_ok=True)
                shutil.copy2(real_entry, dest_file)
            except OSError as exc:
                log_suppressed(_logger, f"Failed staging project asset {rel_path!r}", exc)

    _walk_stage(real_root, "", frozenset({real_root}))
    return dest_dir


_UNSAFE_TEX_FILENAME_RE = re.compile(r"[`$;\"'&|<>()\n\r\x00/\\ \t*?\[\]%#~]")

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
    """Reject TeX entry filenames with shell/glob metacharacters, leading dashes, or path separators."""
    if not tex_name or tex_name.startswith("-") or _UNSAFE_TEX_FILENAME_RE.search(tex_name):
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

    # Append ~/.local/bin only when PATH is non-empty (after system dirs to prevent shadowing)
    if path_parts:
        local_bin = os.path.expanduser("~/.local/bin")
        if os.path.isdir(local_bin) and local_bin not in path_parts:
            path_parts.append(local_bin)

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

    # Check rootless bundled / user-space Tectonic & Typst locations.
    # When caller passes explicit isolated `search_path=""`, respect explicit env overrides
    # (`MULTIWRITER_TEX_BUNDLE`, `LOCALAPPDATA`) without leaking host `~/.local/share/multi-writer/tex_bundle`
    # or repo-local `tex_bundle/`.
    isolated_empty_path = (search_path is not None and not str(search_path).strip())
    app_roots: List[str] = []
    if not isolated_empty_path:
        app_roots.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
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
    if not isolated_empty_path:
        user_share_bundle = os.path.expanduser("~/.local/share/multi-writer/tex_bundle")
        tectonic_candidates.append(os.path.join(user_share_bundle, "tectonic"))
        tectonic_candidates.append(os.path.join(user_share_bundle, "tectonic.exe"))
        typst_candidates.append(os.path.join(user_share_bundle, "typst"))
        typst_candidates.append(os.path.join(user_share_bundle, "typst.exe"))

    def _is_exec_file(cand_path: str) -> bool:
        return bool(cand_path and os.path.isfile(cand_path))

    bundled_tectonic: Optional[str] = None
    for cand in tectonic_candidates:
        if _is_exec_file(cand):
            bundled_tectonic = os.path.abspath(cand)
            break

    bundled_typst: Optional[str] = None
    for cand in typst_candidates:
        if _is_exec_file(cand):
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
    bibtex_bin = _which("bibtex")
    biber_bin = _which("biber")
    makeindex_bin = _which("makeindex")
    libreoffice_bin = _which("soffice") or _which("libreoffice")
    pdftoppm_bin = _which("pdftoppm")
    gs_bin = _which("gs") or _which("gswin64c") or _which("gswin32c")

    # latexmk is a build wrapper and cannot compile PDFs without a runnable TeX
    # compiler backend (pdflatex, xelatex, or lualatex). On bare-PATH CI runners
    # where ~/.local/bin/latexmk exists alone without pdflatex, do NOT report
    # latexmk as ready (which would fail with exit 127); fall back cleanly.
    has_latex_backend = bool(pdflatex_bin or xelatex_bin or lualatex_bin)
    if latexmk_bin and not has_latex_backend:
        latexmk_bin = None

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
        "bibtex": bibtex_bin,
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
        ("\u2009", " "), ("\u202f", " "), ("\u200b", ""), ("\ufeff", ""),
        ("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'),
        ("\u2265", ">="), ("\u2264", "<="), ("\u2260", "!="), ("\u2248", "~="),
        ("\u2261", "==="), ("\u2243", "~="), ("\u221d", "~"), ("\u00b1", "+/-"), ("\u00d7", "x"),
        ("\u00b7", "*"), ("\u22c5", "*"), ("\u2217", "*"),
        ("\u2192", "->"), ("\u27f6", "->"), ("\u2190", "<-"), ("\u27f5", "<-"),
        ("\u2194", "<->"), ("\u27f7", "<->"),
        ("\u21d2", "=>"), ("\u27f9", "=>"), ("\u21d0", "<="), ("\u27f8", "<="),
        ("\u21d4", "<=>"), ("\u27fa", "<=>"),
        ("\u221e", "inf"), ("\u221a", "sqrt"), ("\u2211", "sum"),
        ("\u220f", "prod"), ("\u222b", "int"), ("\u2202", "d"), ("\u2207", "nabla"),
        ("\u2208", " in "), ("\u2209", " not in "), ("\u2282", " subset "),
        ("\u2286", " subseteq "), ("\u222a", " U "), ("\u2229", " cap "),
        ("\u2205", "{}"), ("\u2200", "forall "), ("\u2203", "exists "),
        ("\u2227", " AND "), ("\u2228", " OR "),
        ("\u2026", "..."), ("\u22ef", "..."), ("\u2022", "*"),
        ("\u2020", "*"), ("\u2021", "**"), ("\u2713", "[ok]"), ("\u2714", "[ok]"),
        ("\u03b1", "alpha"), ("\u03b2", "beta"), ("\u03b3", "gamma"), ("\u03b4", "delta"),
        ("\u03b5", "epsilon"), ("\u03f5", "epsilon"), ("\u03b6", "zeta"), ("\u03b7", "eta"),
        ("\u03b8", "theta"), ("\u03d1", "theta"), ("\u03ba", "kappa"), ("\u03bb", "lambda"),
        ("\u03bc", "mu"), ("\u03bd", "nu"), ("\u03be", "xi"), ("\u03c0", "pi"),
        ("\u03c1", "rho"), ("\u03c3", "sigma"), ("\u03c4", "tau"),
        ("\u03c6", "phi"), ("\u03d5", "phi"), ("\u03c7", "chi"), ("\u03c8", "psi"), ("\u03c9", "omega"),
        ("\u0393", "Gamma"), ("\u0394", "Delta"), ("\u0398", "Theta"), ("\u039b", "Lambda"),
        ("\u03a0", "Pi"), ("\u03a3", "Sigma"), ("\u03a6", "Phi"), ("\u03a8", "Psi"), ("\u03a9", "Omega"),
        ("\U0001d4ae", "S"), ("\U0001d4ad", "R"), ("\U0001d4ab", "P"), ("\U0001d4ac", "Q"),
        ("\U0001d49e", "C"), ("\U0001d49f", "D"), ("\U0001d4a9", "N"),
        ("\u211d", "R"), ("\u2115", "N"), ("\u2124", "Z"),
        ("\u0304", "_bar"), ("\u0302", "^"), ("\u0303", "~"),
        ("\u2070", "^0"), ("\u00b9", "^1"), ("\u00b2", "^2"), ("\u00b3", "^3"),
        ("\u2074", "^4"), ("\u2075", "^5"), ("\u2076", "^6"), ("\u2077", "^7"),
        ("\u2078", "^8"), ("\u2079", "^9"), ("\u207a", "^+"), ("\u207b", "^-"),
        ("\u207f", "^n"), ("\u2071", "^i"),
        ("\u2080", "_0"), ("\u2081", "_1"), ("\u2082", "_2"), ("\u2083", "_3"),
        ("\u2084", "_4"), ("\u2085", "_5"), ("\u2086", "_6"), ("\u2087", "_7"),
        ("\u2088", "_8"), ("\u2089", "_9"), ("\u208a", "_+"), ("\u208b", "_-"),
        ("\u1d62", "_i"), ("\u2c7c", "_j"),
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
    """Word-wrap paragraph text cleanly to `max_chars` preserving explicit newlines and breaking long tokens."""
    max_c = max(6, int(max_chars))
    out_lines: List[str] = []
    for raw_line in (text or "").splitlines():
        words = raw_line.split()
        if not words:
            continue
        cur = ""
        for w in words:
            if not cur:
                while len(w) > max_c:
                    out_lines.append(w[:max_c])
                    w = w[max_c:]
                cur = w
            elif len(cur) + 1 + len(w) <= max_c:
                cur = f"{cur} {w}"
            else:
                out_lines.append(cur)
                while len(w) > max_c:
                    out_lines.append(w[:max_c])
                    w = w[max_c:]
                cur = w
        if cur:
            out_lines.append(cur)
    return out_lines


def render_docx_to_builtin_pdf(
    docx_path: str,
    output_pdf: str,
    layout: Optional[Dict[str, Any]] = None,
    embed_images: bool = True,
) -> Dict[str, Any]:
    """Generate a real, standards-compliant multi-page PDF-1.4 directly from a `.docx` using pure Python.

    Produces a genuine `pypdf.PdfReader`-readable multi-page PDF honoring page dimensions, margins,
    headings, page breaks, body paragraphs, tables, captions, embedded PNG/JPEG images (as real
    PDF `/XObject` `/Subtype /Image` streams), and equation text with ZERO external binaries.
    Honestly reports `parity_tier="text_only_fallback"` and tracks any flattened tables, flattened
    OMML math, or dropped images so callers NEVER mistake a fallback PDF for full certified parity.
    """
    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
    R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    W = f"{{{W_NS}}}"
    M = f"{{{M_NS}}}"
    A = f"{{{A_NS}}}"
    R = f"{{{R_NS}}}"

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
    docx_images_total = 0
    embedded_image_payloads: List[Dict[str, Any]] = []
    flattened_tables_count = 0
    flattened_omml_count = 0

    def _prepare_pdf_image(raw_bytes: bytes) -> Optional[Dict[str, Any]]:
        if not embed_images or not raw_bytes:
            return None
        try:
            from PIL import Image

            with Image.open(io.BytesIO(raw_bytes)) as im:
                # Composite RGBA / LA / transparent palette images over pure white so logos never turn black!
                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    rgba = im.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    rgb = bg
                else:
                    rgb = im.convert("RGB")
                iw, ih = rgb.size
                if iw <= 0 or ih <= 0:
                    return None
                # Cap extreme dimensions cleanly to keep pure-Python PDF size bounded
                max_dim = 1200
                if max(iw, ih) > max_dim:
                    scale_f = max_dim / float(max(iw, ih))
                    iw = max(1, int(round(iw * scale_f)))
                    ih = max(1, int(round(ih * scale_f)))
                    rgb = rgb.resize((iw, ih), Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS)
                comp = zlib.compress(rgb.tobytes(), level=6)
                return {"width": iw, "height": ih, "data": comp}
        except Exception as exc:
            log_suppressed(_logger, "Failed preparing raster image for built-in PDF XObject", exc)
            return None

    def _builtin_fail(msg: str) -> Dict[str, Any]:
        return {
            "passed": False,
            "pdf_path": os.path.abspath(output_pdf),
            "engine": "builtin",
            "pdf_engine_used": "builtin",
            "parity_tier": "text_only_fallback",
            "degraded_features": [],
            "pages": 0,
            "returncode": 1,
            "latex_errors": 0,
            "undefined_refs": 0,
            "undefined_cites": 0,
            "error": msg,
        }

    try:
        zf_ctx = zipfile.ZipFile(docx_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        return _builtin_fail(f"Corrupt or unreadable DOCX archive: {exc}")

    with zf_ctx as zf:
        namelist = set(zf.namelist())
        if "word/document.xml" not in namelist:
            return _builtin_fail("Invalid DOCX archive: missing word/document.xml")
        doc_info = zf.getinfo("word/document.xml")
        if doc_info.file_size > 50 * 1024 * 1024:
            return _builtin_fail("DOCX word/document.xml exceeds safe 50 MB limit")
        try:
            root = ET.fromstring(zf.read("word/document.xml"))
        except (ET.ParseError, zipfile.BadZipFile, OSError) as exc:
            return _builtin_fail(f"Malformed word/document.xml in DOCX: {exc}")
        flattened_omml_count = len(root.findall(f".//{M}oMath"))

        # Map relationship IDs -> word/media/* zip paths for embedded drawing extraction
        rel_map: Dict[str, str] = {}
        if "word/_rels/document.xml.rels" in namelist:
            try:
                rels_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
                for rel_el in rels_root:
                    rid = rel_el.get("Id")
                    target = (rel_el.get("Target") or "").replace("\\", "/")
                    if rid and target:
                        norm_target = target.lstrip("/")
                        if not norm_target.startswith("word/"):
                            norm_target = "word/" + norm_target
                        rel_map[rid] = norm_target
            except Exception as exc:
                log_suppressed(_logger, "Failed parsing word/_rels/document.xml.rels in built-in PDF writer", exc)

        default_geom = (w_pt, h_pt, m_top, m_bot, m_left, m_right)

        def _parse_sect_geom(sect_el: Optional[ET.Element]) -> Tuple[float, float, float, float, float, float]:
            if sect_el is None or layout:
                return default_geom
            gw, gh, gmt, gmb, gml, gmr = default_geom
            pgSz = sect_el.find(f"{W}pgSz")
            if pgSz is not None:
                try:
                    w_tw = int(pgSz.get(f"{W}w", "11906"))
                    h_tw = int(pgSz.get(f"{W}h", "16838"))
                    gw = w_tw / 20.0
                    gh = h_tw / 20.0
                    if (pgSz.get(f"{W}orient") or "").lower() == "landscape" and gw < gh:
                        gw, gh = gh, gw
                except ValueError as exc:
                    log_suppressed(_logger, "Failed parsing DOCX pgSz in built-in PDF writer", exc)
            pgMar = sect_el.find(f"{W}pgMar")
            if pgMar is not None:
                try:
                    gmt = int(pgMar.get(f"{W}top", "1440")) / 20.0
                    gmb = int(pgMar.get(f"{W}bottom", "1440")) / 20.0
                    gml = int(pgMar.get(f"{W}left", "1440")) / 20.0
                    gmr = int(pgMar.get(f"{W}right", "1440")) / 20.0
                except ValueError as exc:
                    log_suppressed(_logger, "Failed parsing DOCX pgMar in built-in PDF writer", exc)
            return (gw, gh, gmt, gmb, gml, gmr)

        def _extract_omml_readable(el: ET.Element) -> str:
            tag = el.tag
            if tag == f"{M}t":
                return el.text or ""
            if tag == f"{M}d":
                dPr = el.find(f"{M}dPr")
                beg = "("
                end = ")"
                sep = ","
                if dPr is not None:
                    bc = dPr.find(f"{M}begChr")
                    ec = dPr.find(f"{M}endChr")
                    sc = dPr.find(f"{M}sepChr")
                    if bc is not None and bc.get(f"{M}val") is not None:
                        beg = bc.get(f"{M}val") or ""
                    if ec is not None and ec.get(f"{M}val") is not None:
                        end = ec.get(f"{M}val") or ""
                    if sc is not None and sc.get(f"{M}val") is not None:
                        sep = sc.get(f"{M}val") or ","
                inner = sep.join(_extract_omml_readable(e) for e in el.findall(f"{M}e"))
                return f"{beg}{inner}{end}"
            if tag == f"{M}f":
                num_el = el.find(f"{M}num")
                den_el = el.find(f"{M}den")
                num = _extract_omml_readable(num_el) if num_el is not None else ""
                den = _extract_omml_readable(den_el) if den_el is not None else ""
                return f"({num})/({den})"
            if tag == f"{M}sSup":
                base = _extract_omml_readable(el.find(f"{M}e")) if el.find(f"{M}e") is not None else ""
                sup = _extract_omml_readable(el.find(f"{M}sup")) if el.find(f"{M}sup") is not None else ""
                return f"{base}^({sup})" if len(sup) > 1 else f"{base}^{sup}"
            if tag == f"{M}sSub":
                base = _extract_omml_readable(el.find(f"{M}e")) if el.find(f"{M}e") is not None else ""
                sub = _extract_omml_readable(el.find(f"{M}sub")) if el.find(f"{M}sub") is not None else ""
                return f"{base}_({sub})" if len(sub) > 1 else f"{base}_{sub}"
            if tag == f"{M}sSubSup":
                base = _extract_omml_readable(el.find(f"{M}e")) if el.find(f"{M}e") is not None else ""
                sub = _extract_omml_readable(el.find(f"{M}sub")) if el.find(f"{M}sub") is not None else ""
                sup = _extract_omml_readable(el.find(f"{M}sup")) if el.find(f"{M}sup") is not None else ""
                return f"{base}_{sub}^{sup}"
            if tag == f"{M}rad":
                e_el = el.find(f"{M}e")
                inner = _extract_omml_readable(e_el) if e_el is not None else ""
                return f"sqrt({inner})"
            if tag == f"{M}nary":
                naryPr = el.find(f"{M}naryPr")
                chr_el = naryPr.find(f"{M}chr") if naryPr is not None else None
                sym = (chr_el.get(f"{M}val") if chr_el is not None else None) or "sum"
                sub_el = el.find(f"{M}sub")
                sup_el = el.find(f"{M}sup")
                e_el = el.find(f"{M}e")
                sub_s = f"_({ _extract_omml_readable(sub_el) })" if sub_el is not None and _extract_omml_readable(sub_el) else ""
                sup_s = f"^({ _extract_omml_readable(sup_el) })" if sup_el is not None and _extract_omml_readable(sup_el) else ""
                body_s = _extract_omml_readable(e_el) if e_el is not None else ""
                return f"{sym}{sub_s}{sup_s} {body_s}"
            return "".join(_extract_omml_readable(ch) for ch in el)

        def _extract_p_text(p_el: ET.Element) -> str:
            parts: List[str] = []
            for child in p_el:
                if child.tag in (f"{M}oMath", f"{M}oMathPara"):
                    parts.append(_extract_omml_readable(child))
                elif child.tag == f"{W}pPr":
                    continue
                else:
                    for sub in child.iter():
                        if sub.tag == f"{W}t" and sub.text:
                            parts.append(sub.text)
                        elif sub.tag in (f"{M}oMath", f"{M}oMathPara"):
                            parts.append(_extract_omml_readable(sub))
            return "".join(parts).strip()

        def _is_data_table_el(tbl_el: ET.Element) -> bool:
            rows_el = tbl_el.findall(f"./{W}tr")
            if not rows_el:
                return False
            tblPr = tbl_el.find(f"{W}tblPr")
            tblBorders = tblPr.find(f"{W}tblBorders") if tblPr is not None else None
            explicitly_borderless = False
            has_visible = False
            if tblBorders is not None:
                b_els = list(tblBorders)
                if b_els:
                    vis = [b for b in b_els if (b.get(f"{W}val") or "").strip().lower() not in ("", "none", "nil")]
                    has_visible = len(vis) > 0
                    explicitly_borderless = not has_visible
            if len(rows_el) == 1:
                if explicitly_borderless:
                    return False
                if not has_visible and (len(rows_el[0].findall(f"./{W}tc")) == 1 or tbl_el.find(f".//{M}oMath") is not None):
                    return False
            elif explicitly_borderless and all(r.find(f".//{M}oMath") is not None for r in rows_el):
                return False
            return True

        body = root.find(f"{W}body")
        section_blocks: List[Dict[str, Any]] = []
        if body is not None:
            for child in body:
                if child.tag == f"{W}sectPr":
                    blocks.append({"kind": "section", "geom": _parse_sect_geom(child)})
                    blocks.extend(section_blocks)
                    section_blocks = []
                elif child.tag == f"{W}p":
                    pPr = child.find(f"{W}pPr")
                    style_id = ""
                    pbb = False
                    inline_sect = None
                    if pPr is not None:
                        ps = pPr.find(f"{W}pStyle")
                        if ps is not None:
                            style_id = ps.get(f"{W}val", "")
                        if pPr.find(f"{W}pageBreakBefore") is not None:
                            pbb = True
                        inline_sect = pPr.find(f"{W}sectPr")
                    has_br_page = any(
                        br.get(f"{W}type") == "page" for br in child.findall(f".//{W}br")
                    )
                    if pbb:
                        section_blocks.append({"kind": "pagebreak"})

                    # Detect embedded drawings/images (<a:blip r:embed="...">)
                    for blip in child.findall(f".//{A}blip"):
                        rid = blip.get(f"{R}embed")
                        if rid and rid in rel_map:
                            media_member = rel_map[rid]
                            if media_member in namelist:
                                docx_images_total += 1
                                img_payload = _prepare_pdf_image(zf.read(media_member))
                                if img_payload is not None:
                                    img_idx = len(embedded_image_payloads)
                                    embedded_image_payloads.append(img_payload)
                                    section_blocks.append({"kind": "image", "img_idx": img_idx})

                    txt = _extract_p_text(child)
                    if txt:
                        sl = style_id.lower()
                        if "heading1" in sl or sl == "title":
                            section_blocks.append({"kind": "heading", "level": 1, "text": txt})
                        elif "heading2" in sl:
                            section_blocks.append({"kind": "heading", "level": 2, "text": txt})
                        elif "heading3" in sl:
                            section_blocks.append({"kind": "heading", "level": 3, "text": txt})
                        elif "heading" in sl:
                            section_blocks.append({"kind": "heading", "level": 4, "text": txt})
                        elif "code" in sl:
                            section_blocks.append({"kind": "code", "text": txt})
                        elif "caption" in sl or "tablenote" in sl:
                            section_blocks.append({"kind": "caption", "text": txt})
                        else:
                            section_blocks.append({"kind": "body", "text": txt})
                    if has_br_page:
                        section_blocks.append({"kind": "pagebreak"})
                    if inline_sect is not None:
                        blocks.append({"kind": "section", "geom": _parse_sect_geom(inline_sect)})
                        blocks.extend(section_blocks)
                        section_blocks = []
                elif child.tag == f"{W}tbl":
                    is_data = _is_data_table_el(child)
                    if is_data:
                        flattened_tables_count += 1
                    tbl_rows: List[List[str]] = []
                    header_row_count = 0
                    in_header = True
                    for tr in child.findall(f"./{W}tr"):
                        trPr = tr.find(f"{W}trPr")
                        is_hdr_tr = trPr is not None and trPr.find(f"{W}tblHeader") is not None
                        cell_strs: List[str] = []
                        for tc in tr.findall(f"./{W}tc"):
                            ct = " ".join(_extract_p_text(tp) for tp in tc.findall(f".//{W}p"))
                            ct = re.sub(r"\s+", " ", ct).strip()
                            cell_strs.append(ct)
                        if any(cell_strs):
                            tbl_rows.append(cell_strs)
                            if in_header and is_hdr_tr:
                                header_row_count += 1
                            else:
                                in_header = False
                    if tbl_rows:
                        if is_data and header_row_count == 0:
                            header_row_count = 1
                        has_math = child.find(f".//{M}oMath") is not None
                        section_blocks.append({
                            "kind": "table",
                            "rows": tbl_rows,
                            "header_rows": header_row_count,
                            "is_data": is_data,
                            "has_math": has_math,
                        })
            if section_blocks:
                blocks.extend(section_blocks)

    if not blocks:
        blocks.append({"kind": "body", "text": "Empty document."})

    # Layout into per-section pages of PDF drawing commands + per-page MediaBox & XObject refs
    first_geom = default_geom
    for b in blocks:
        if b.get("kind") == "section":
            first_geom = b["geom"]
            break

    w_pt, h_pt, m_top, m_bot, m_left, m_right = first_geom
    usable_w = max(180.0, w_pt - m_left - m_right)
    usable_h = max(180.0, h_pt - m_top - m_bot - 24.0)
    pages_ops: List[List[bytes]] = [[]]
    pages_images: List[List[int]] = [[]]
    pages_geom: List[Tuple[float, float, float, float, float, float]] = [first_geom]
    y = h_pt - m_top
    page_has_content = False

    def _new_page(geom: Optional[Tuple[float, float, float, float, float, float]] = None) -> None:
        nonlocal w_pt, h_pt, m_top, m_bot, m_left, m_right, usable_w, usable_h, y, page_has_content
        if geom is not None:
            w_pt, h_pt, m_top, m_bot, m_left, m_right = geom
            usable_w = max(180.0, w_pt - m_left - m_right)
            usable_h = max(180.0, h_pt - m_top - m_bot - 24.0)
        pages_ops.append([])
        pages_images.append([])
        pages_geom.append((w_pt, h_pt, m_top, m_bot, m_left, m_right))
        y = h_pt - m_top
        page_has_content = False

    def _apply_section_geom(geom: Tuple[float, float, float, float, float, float]) -> None:
        nonlocal w_pt, h_pt, m_top, m_bot, m_left, m_right, usable_w, usable_h, y
        cur_g = (w_pt, h_pt, m_top, m_bot, m_left, m_right)
        geom_changed = any(abs(a - b) > 1.0 for a, b in zip(cur_g, geom))
        if not page_has_content:
            w_pt, h_pt, m_top, m_bot, m_left, m_right = geom
            usable_w = max(180.0, w_pt - m_left - m_right)
            usable_h = max(180.0, h_pt - m_top - m_bot - 24.0)
            pages_geom[-1] = geom
            y = h_pt - m_top
        elif geom_changed:
            _new_page(geom)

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

    def _draw_rule(x1: float, y_pos: float, x2: float, lw: float = 0.6) -> None:
        nonlocal page_has_content
        pages_ops[-1].append(
            f"q {lw:.2f} w 0.15 0.18 0.22 RG {x1:.2f} {y_pos:.2f} m {x2:.2f} {y_pos:.2f} l S Q".encode("ascii")
        )
        page_has_content = True

    def _render_booktabs_table(tbl_rows: List[List[str]], header_rows: int) -> None:
        nonlocal y, page_has_content
        n_cols = max(len(r) for r in tbl_rows)
        if n_cols <= 0:
            return
        norm_rows = [r + [""] * (n_cols - len(r)) for r in tbl_rows]
        if n_cols >= 10:
            fsz = 6.5
        elif n_cols >= 7:
            fsz = 7.5
        else:
            fsz = 8.5
        lead = fsz * 1.25
        pad_x = 3.5
        pad_y = 2.5

        # Proportional column widths bounded so every column remains legible inside usable_w
        weights: List[float] = []
        for ci in range(n_cols):
            lens = [len(r[ci]) for r in norm_rows]
            lens_sorted = sorted(lens)
            p85 = lens_sorted[int(0.85 * (len(lens_sorted) - 1))] if lens_sorted else 6
            w_est = max(6.0, min(42.0, float(max(lens[0] if lens else 6, p85))))
            weights.append(w_est)
        w_sum = sum(weights) or 1.0
        min_col = min(32.0, usable_w / float(n_cols))
        col_ws = [max(min_col, usable_w * (wt / w_sum)) for wt in weights]
        scale_c = usable_w / sum(col_ws)
        col_ws = [cw * scale_c for cw in col_ws]

        def _wrap_row(row: List[str], is_hdr: bool) -> Tuple[List[List[str]], float]:
            char_w = fsz * (0.58 if is_hdr else 0.53)
            wrapped_cells: List[List[str]] = []
            max_lines = 1
            for cell, cw in zip(row, col_ws):
                mc = max(4, int((cw - 2.0 * pad_x) / max(1.0, char_w)))
                lines = _wrap_pdf_lines(cell, mc) if cell.strip() else [""]
                wrapped_cells.append(lines)
                max_lines = max(max_lines, len(lines))
            row_h = max_lines * lead + 2.0 * pad_y
            return wrapped_cells, row_h

        hdr_count = min(max(1, header_rows), len(norm_rows))
        hdr_wrapped = [_wrap_row(r, True) for r in norm_rows[:hdr_count]]
        hdr_total_h = sum(rh for _, rh in hdr_wrapped) + 4.0

        def _draw_row_cells(wrapped_cells: List[List[str]], row_h: float, is_hdr: bool) -> None:
            nonlocal y, page_has_content
            top_y = y
            font_k = b"F2" if is_hdr else b"F1"
            cx = m_left
            for lines, cw in zip(wrapped_cells, col_ws):
                for li, ln in enumerate(lines):
                    if ln:
                        ty = top_y - pad_y - fsz * 0.85 - li * lead
                        esc = _pdf_escape_literal(ln)
                        pages_ops[-1].append(
                            b"BT /" + font_k + f" {fsz:.1f} Tf 1 0 0 1 {cx + pad_x:.2f} {ty:.2f} Tm (".encode("ascii") + esc + b") Tj ET"
                        )
                cx += cw
            y = top_y - row_h
            page_has_content = True

        def _start_table_header() -> None:
            nonlocal y
            _draw_rule(m_left, y, m_left + usable_w, lw=1.0)
            y -= 2.0
            for wc, rh in hdr_wrapped:
                _draw_row_cells(wc, rh, True)
            _draw_rule(m_left, y, m_left + usable_w, lw=0.6)
            y -= 2.0

        # Ensure header + at least 1 body row fit on current page
        first_body_h = _wrap_row(norm_rows[hdr_count], False)[1] if len(norm_rows) > hdr_count else 14.0
        if y - (hdr_total_h + first_body_h + 6.0) < m_bot + 16.0 and page_has_content:
            _new_page()
        y -= 4.0
        _start_table_header()

        for row in norm_rows[hdr_count:]:
            wc, rh = _wrap_row(row, False)
            if y - rh - 4.0 < m_bot + 16.0 and page_has_content:
                _draw_rule(m_left, y, m_left + usable_w, lw=0.8)
                _new_page()
                _start_table_header()
            _draw_row_cells(wc, rh, False)

        _draw_rule(m_left, y, m_left + usable_w, lw=1.0)
        y -= 8.0

    for blk in blocks:
        kind = blk["kind"]
        if kind == "section":
            _apply_section_geom(blk["geom"])
            continue
        if kind == "pagebreak":
            if page_has_content:
                _new_page()
            continue

        if kind == "image":
            img_idx = int(blk["img_idx"])
            payload = embedded_image_payloads[img_idx]
            iw = float(payload["width"])
            ih = float(payload["height"])
            max_draw_w = min(usable_w, 460.0)
            max_draw_h = min(usable_h * 0.58, 360.0)
            aspect = ih / max(1.0, iw)
            draw_w = min(max_draw_w, iw * 0.72)
            draw_h = draw_w * aspect
            if draw_h > max_draw_h:
                draw_h = max_draw_h
                draw_w = draw_h / max(1e-6, aspect)
            if y - draw_h - 12.0 < m_bot + 16.0 and page_has_content:
                _new_page()
            y -= draw_h
            x_img = m_left + max(0.0, (usable_w - draw_w) / 2.0)
            im_name = f"Im{img_idx + 1}"
            pages_ops[-1].append(
                f"q {draw_w:.2f} 0 0 {draw_h:.2f} {x_img:.2f} {y:.2f} cm /{im_name} Do Q".encode("ascii")
            )
            if img_idx not in pages_images[-1]:
                pages_images[-1].append(img_idx)
            y -= 10.0
            page_has_content = True
            continue

        if kind == "table":
            tbl_rows = blk["rows"]
            if not blk.get("is_data") and blk.get("has_math"):
                # Borderless equation layout table: center formula + right-align equation tag
                for r in tbl_rows:
                    non_empty = [c for c in r if c.strip()]
                    if not non_empty:
                        continue
                    eq_txt = non_empty[0]
                    tag_txt = non_empty[-1] if len(non_empty) > 1 and non_empty[-1].startswith("(") else ""
                    fsz = 10.0
                    max_chars = int((usable_w - 60.0) / (fsz * 0.55))
                    lines = _wrap_pdf_lines(eq_txt, max_chars)
                    for li, ln in enumerate(lines):
                        lw_est = len(_pdf_sanitize_text(ln)) * fsz * 0.50
                        x_eq = max(m_left + 8.0, m_left + (usable_w - lw_est) * 0.5)
                        _draw_line("F1", fsz, ln, x_eq)
                        if li == 0 and tag_txt:
                            tag_x = m_left + usable_w - len(tag_txt) * fsz * 0.55
                            esc_t = _pdf_escape_literal(tag_txt)
                            pages_ops[-1].append(
                                b"BT /F1 9.5 Tf 1 0 0 1 "
                                + f"{tag_x:.2f} {y + (fsz * max(1.15, line_spacing) - fsz):.2f} Tm (".encode("ascii")
                                + esc_t
                                + b") Tj ET"
                            )
                y -= 4.0
            else:
                _render_booktabs_table(tbl_rows, int(blk.get("header_rows", 1)))
            continue

        txt = blk.get("text", "")
        if kind == "heading":
            lvl = blk.get("level", 1)
            fsz = {1: 15.0, 2: 13.0, 3: 11.5, 4: 11.0}.get(lvl, 11.5)
            sp_before = 12.0 if page_has_content else 0.0
            if y - sp_before - fsz * 2.2 < m_bot + 16.0 and page_has_content:
                _new_page()
            elif page_has_content:
                y -= sp_before
            # Conservative bold uppercase character width factor prevents right-margin clipping
            max_chars = int(usable_w / (fsz * 0.62))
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
            max_chars = int(usable_w / (fsz * 0.54))
            for ln in _wrap_pdf_lines(txt, max_chars):
                _draw_line("F1", fsz, ln, m_left)
            y -= 4.0
        else:
            fsz = max(8.0, min(18.0, base_font_pt))
            max_chars = int(usable_w / (fsz * 0.54))
            for ln in _wrap_pdf_lines(txt, max_chars):
                _draw_line("F1", fsz, ln, m_left)
            y -= 5.0

    # Drop trailing empty page if an explicit pagebreak ended the document
    if len(pages_ops) > 1 and not pages_ops[-1]:
        pages_ops.pop()
        pages_images.pop()
        pages_geom.pop()

    total_pages = len(pages_ops)
    for p_idx, (ops, pgeom) in enumerate(zip(pages_ops, pages_geom), start=1):
        pw_p, _ph_p, _pmt, pmb, pml, _pmr = pgeom
        footer_txt = str(p_idx)
        fx = max(pml, pw_p / 2.0 - 4.0)
        fy = max(18.0, pmb / 2.0)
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

    # Emit Image XObjects (Obj 6+)
    image_obj_ids: Dict[int, int] = {}
    for idx_im, payload in enumerate(embedded_image_payloads):
        im_obj_id = len(objects) + 1
        image_obj_ids[idx_im] = im_obj_id
        comp_bytes = payload["data"]
        hdr = (
            f"<< /Type /XObject /Subtype /Image /Width {payload['width']} /Height {payload['height']} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length {len(comp_bytes)} >>\nstream\n"
        ).encode("ascii")
        objects.append(hdr + comp_bytes + b"\nendstream")

    page_obj_ids: List[int] = []
    for ops, pg_imgs, pgeom in zip(pages_ops, pages_images, pages_geom):
        pw_p, ph_p = pgeom[0], pgeom[1]
        stream_data = b"\n".join(ops) + b"\n"
        content_obj_id = len(objects) + 1
        objects.append(
            f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"endstream"
        )
        xobj_res = ""
        if pg_imgs:
            xobj_entries = " ".join(f"/Im{im_i + 1} {image_obj_ids[im_i]} 0 R" for im_i in pg_imgs)
            xobj_res = f" /XObject << {xobj_entries} >>"
        page_obj_id = len(objects) + 1
        page_obj_ids.append(page_obj_id)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw_p:.2f} {ph_p:.2f}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >>{xobj_res} >> "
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
    except Exception as exc:
        log_suppressed(_logger, "Failed verifying built-in PDF page count via pypdf", exc)

    pdf_images_embedded = len(embedded_image_payloads)
    dropped_images = max(0, docx_images_total - pdf_images_embedded)
    degraded: List[str] = []
    if dropped_images > 0:
        degraded.append("dropped_images")
    elif docx_images_total > 0:
        degraded.append("builtin_self_derived_images")
    if flattened_omml_count > 0:
        degraded.append("flattened_omml_math")
    if flattened_tables_count > 0:
        degraded.append("flattened_tables")

    return {
        "passed": os.path.isfile(output_pdf) and os.path.getsize(output_pdf) > 200,
        "pdf_path": os.path.abspath(output_pdf),
        "pages": pages_verified,
        "engine": "builtin",
        "pdf_engine_used": "builtin",
        "parity_tier": "text_only_fallback",
        "docx_images": docx_images_total,
        "pdf_images": pdf_images_embedded,
        "dropped_images": dropped_images,
        "flattened_tables": flattened_tables_count,
        "flattened_omml_math": flattened_omml_count,
        "degraded_features": degraded,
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
            except Exception as exc:
                log_suppressed(_logger, "Failed reading LibreOffice PDF page count", exc)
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
                except OSError as exc:
                    log_suppressed(_logger, f"Failed removing untrusted latexmkrc {full_p!r}", exc)
    return stripped


_UNSAFE_TEX_DRIVER_RE = re.compile(r"[`$;\"'&|<>()\n\r\x00\\%]")


def _format_latexmk_driver(drv: str, driver_bin: Optional[str]) -> str:
    """Format a safe TeX compiler executable path for latexmk's driver option."""
    if not driver_bin:
        return drv
    candidate = driver_bin
    # Normalize Windows drive-letter backslashes to POSIX '/' (accepted natively by Perl latexmk & Windows CreateProcess)
    if os.name == "nt" or re.match(r"^[A-Za-z]:\\", candidate):
        candidate = candidate.replace("\\", "/")
    if _UNSAFE_TEX_DRIVER_RE.search(candidate):
        return drv
    if any(ch.isspace() for ch in candidate):
        return f'"{candidate}"'
    return candidate


def _build_latexmk_cmd(
    latexmk_bin: str,
    tex_name: str,
    allow_trusted_rc: bool = False,
    tex_driver: str = "pdflatex",
    driver_bin: Optional[str] = None,
) -> List[str]:
    """Build hardened `latexmk` command with `-norc`, `-no-shell-escape`, and `--` forwarded to the TeX engine."""
    _validate_safe_tex_filename(tex_name)
    safe_tex = tex_name if tex_name.startswith("./") else f"./{tex_name}"
    drv = tex_driver if tex_driver in ("pdflatex", "xelatex", "lualatex") else "pdflatex"
    drv_exe = _format_latexmk_driver(drv, driver_bin)
    cmd = [latexmk_bin]
    if not allow_trusted_rc:
        cmd.append("-norc")
    if drv == "xelatex":
        cmd.extend([
            "-xelatex",
            "-no-shell-escape",
            "-interaction=nonstopmode",
            "-file-line-error",
            f"-xelatex={drv_exe} -no-shell-escape %O -- %S",
            safe_tex,
        ])
    elif drv == "lualatex":
        cmd.extend([
            "-lualatex",
            "-no-shell-escape",
            "-interaction=nonstopmode",
            "-file-line-error",
            f"-lualatex={drv_exe} -no-shell-escape %O -- %S",
            safe_tex,
        ])
    else:
        cmd.extend([
            "-pdf",
            "-no-shell-escape",
            "-interaction=nonstopmode",
            "-file-line-error",
            f"-pdflatex={drv_exe} -no-shell-escape %O -- %S",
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
        except OSError as exc:
            log_suppressed(_logger, "Failed staging .texmf/nomencl.ist for makeindex", exc)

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
    air_gapped: bool = False,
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
    source_path = os.fspath(source_path)
    output_pdf = os.fspath(output_pdf)
    if work_dir is not None:
        work_dir = os.fspath(work_dir)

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

        if not os.path.exists(source_path):
            raise FileNotFoundError(f"Source path not found: {source_path}")

        if os.path.isfile(source_path) and source_path.lower().endswith(".zip"):
            proj_dir = safe_extract_zip(source_path, build_root)
            main_tex = find_main_tex(proj_dir)
        elif os.path.isdir(source_path):
            proj_dir = os.path.join(build_root, "src")
            _stage_project_directory(
                source_dir=source_path,
                dest_dir=proj_dir,
                exclude_dirs=[build_root],
                exclude_files=[output_pdf],
            )
            main_tex = find_main_tex(proj_dir)
        else:
            abs_source = os.path.abspath(source_path)
            parent_dir = os.path.dirname(abs_source)
            proj_dir = os.path.join(build_root, "src")
            _stage_project_directory(
                source_dir=parent_dir,
                dest_dir=proj_dir,
                entry_tex=abs_source,
                exclude_dirs=[build_root],
                exclude_files=[output_pdf],
            )
            main_tex = os.path.join(proj_dir, os.path.basename(abs_source))
            if not os.path.isfile(main_tex):
                shutil.copy2(abs_source, main_tex)

        if not allow_trusted_rc:
            result["stripped_rc_files"] = _strip_untrusted_latexmkrc(proj_dir)

        result["svg_assets_converted"] = prepare_svg_assets_for_latex(proj_dir)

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
        bibtex_bin = engines.get("bibtex")
        biber_bin = engines.get("biber")
        makeindex_bin = engines.get("makeindex")

        # Defense-in-depth: never invoke latexmk without a runnable TeX backend
        has_latex_backend = bool(pdflatex_bin or xelatex_bin or lualatex_bin)
        if latexmk_bin and not has_latex_backend:
            latexmk_bin = None

        # Ensure directories of resolved TeX tools (e.g. MiKTeX / TeXbin) are on subprocess PATH
        cur_env_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
        for tool_bin in (pdflatex_bin, xelatex_bin, lualatex_bin, bibtex_bin, biber_bin, makeindex_bin):
            if tool_bin:
                tool_dir = os.path.dirname(os.path.abspath(tool_bin))
                if tool_dir and os.path.isdir(tool_dir) and tool_dir not in cur_env_parts:
                    cur_env_parts.insert(0, tool_dir)
        if cur_env_parts:
            env["PATH"] = os.pathsep.join(cur_env_parts)

        eff_air_gapped = bool(air_gapped or os.environ.get("MULTIWRITER_AIR_GAPPED", "").strip() == "1")

        # Detect whether document explicitly requires XeLaTeX/LuaLaTeX (fontspec/unicode-math/polyglossia)
        preferred_latex_driver = "pdflatex"
        try:
            with open(main_tex, "r", encoding="utf-8", errors="ignore") as fh_m:
                head_src = fh_m.read(16384)
            if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b(?:fontspec|unicode-math|polyglossia)\b", head_src):
                if xelatex_bin:
                    preferred_latex_driver = "xelatex"
                elif lualatex_bin:
                    preferred_latex_driver = "lualatex"
        except OSError as exc:
            log_suppressed(_logger, f"Failed scanning {main_tex!r} for Unicode TeX packages", exc)

        if preferred_latex_driver == "pdflatex" and not pdflatex_bin:
            if xelatex_bin:
                preferred_latex_driver = "xelatex"
            elif lualatex_bin:
                preferred_latex_driver = "lualatex"

        # Select native TeX driver according to requested mode, sharing one monotonic deadline
        deadline = time.monotonic() + max(1.0, float(timeout_sec))

        def _rem_timeout() -> float:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise subprocess.TimeoutExpired(cmd=result.get("command") or [req_engine], timeout=timeout_sec)
            return rem

        try:
            if req_engine == "tectonic" or (req_engine == "auto" and not has_latex_backend and tectonic_bin):
                if not tectonic_bin:
                    result["error"] = "Tectonic engine was requested but is not installed (checked bundled tex_bundle and PATH)."
                    return result
                result["engine"] = "tectonic"
                result["pdf_engine_used"] = "tectonic"
                cmd = [tectonic_bin]
                if eff_air_gapped:
                    cmd.append("--only-cached")
                cmd.extend(["--keep-logs", "--outdir", tex_dir, os.path.join(tex_dir, tex_name)])
                result["command"] = cmd
                proc = subprocess.run(cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_rem_timeout())
                result["returncode"] = proc.returncode
            elif latexmk_bin and has_latex_backend:
                result["engine"] = "latexmk"
                result["pdf_engine_used"] = "latexmk"
                resolved_driver_bin = {
                    "pdflatex": pdflatex_bin,
                    "xelatex": xelatex_bin,
                    "lualatex": lualatex_bin,
                }.get(preferred_latex_driver)
                cmd = _build_latexmk_cmd(
                    latexmk_bin,
                    tex_name,
                    allow_trusted_rc=allow_trusted_rc,
                    tex_driver=preferred_latex_driver,
                    driver_bin=resolved_driver_bin,
                )
                result["command"] = cmd
                proc = subprocess.run(cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_rem_timeout())

                # Automatic nomencl.ist fallback when .latexmkrc is disabled/absent
                nlo_path = os.path.join(tex_dir, f"{stem}.nlo")
                nls_path = os.path.join(tex_dir, f"{stem}.nls")
                needs_nomencl = os.path.isfile(nlo_path) and (
                    not os.path.isfile(nls_path) or os.path.getmtime(nlo_path) > os.path.getmtime(nls_path)
                )
                if needs_nomencl and _run_nomencl_makeindex(makeindex_bin, tex_dir, stem, env, int(max(1, _rem_timeout()))):
                    # Force latexmk rerun (-g) because newly generated .nls was absent from pass-1 .fls
                    rerun_cmd = cmd[:-1] + ["-g", cmd[-1]]
                    proc = subprocess.run(rerun_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_rem_timeout())

                result["returncode"] = proc.returncode
            elif has_latex_backend:
                if preferred_latex_driver == "xelatex" and xelatex_bin:
                    driver_name, driver_bin = ("xelatex", xelatex_bin)
                elif preferred_latex_driver == "lualatex" and lualatex_bin:
                    driver_name, driver_bin = ("lualatex", lualatex_bin)
                else:
                    driver_name, driver_bin = (
                        ("pdflatex", pdflatex_bin)
                        if pdflatex_bin
                        else (("xelatex", xelatex_bin) if xelatex_bin else ("lualatex", lualatex_bin))
                    )
                result["engine"] = driver_name
                result["pdf_engine_used"] = driver_name
                base_cmd = _build_pdflatex_cmd(driver_bin, tex_name)
                result["command"] = base_cmd
                proc = subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_rem_timeout())
                bcf_path = os.path.join(tex_dir, f"{stem}.bcf")
                aux_file = os.path.join(tex_dir, f"{stem}.aux")
                if biber_bin and os.path.isfile(bcf_path):
                    subprocess.run([biber_bin, "--", stem], cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_rem_timeout())
                elif bibtex_bin and os.path.isfile(aux_file):
                    try:
                        with open(aux_file, "r", encoding="utf-8", errors="ignore") as afh:
                            aux_txt = afh.read()
                        if r"\citation{" in aux_txt or r"\bibdata{" in aux_txt:
                            subprocess.run([bibtex_bin, "--", stem], cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_rem_timeout())
                    except OSError as exc:
                        log_suppressed(_logger, f"Failed reading {aux_file!r} for bibtex check", exc)
                _run_nomencl_makeindex(makeindex_bin, tex_dir, stem, env, int(max(1, _rem_timeout())))
                subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_rem_timeout())
                proc = subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_rem_timeout())
                result["returncode"] = proc.returncode
            elif req_engine == "auto":
                fb_mode = "docx-exact" if engines.get("has_libreoffice") else "builtin"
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
            else:
                result["error"] = "No native LaTeX engine (latexmk/pdflatex/xelatex/lualatex) is installed on PATH."
                return result
        except subprocess.TimeoutExpired:
            result["error"] = f"TeX compilation timed out after {timeout_sec}s"
            return result
        except OSError as os_exc:
            result["error"] = f"Failed executing TeX engine: {os_exc}"
            return result

        built_pdf = os.path.join(tex_dir, f"{stem}.pdf")
        built_log = os.path.join(tex_dir, f"{stem}.log")
        built_aux = os.path.join(tex_dir, f"{stem}.aux")

        if os.path.isfile(built_log):
            with open(built_log, "r", encoding="utf-8", errors="ignore") as fh:
                log_txt = fh.read()
            result["latex_errors"] = count_latex_log_errors(log_txt)
            undef_refs = len(re.findall(r"Reference [`'][^']+' on page .* undefined", log_txt))
            if undef_refs == 0 and "There were undefined references" in log_txt:
                undef_refs = 1
            undef_cites = len(re.findall(r"Citation [`'][^']+' on page .* undefined", log_txt))
            if undef_cites == 0 and "There were undefined citations" in log_txt:
                undef_cites = 1
            result["undefined_refs"] = undef_refs
            result["undefined_cites"] = undef_cites
            if work_dir:
                result["log_path"] = built_log

        if os.path.isfile(built_pdf) and os.path.getsize(built_pdf) > 1000:
            os.makedirs(os.path.dirname(os.path.abspath(output_pdf)), exist_ok=True)
            shutil.copy2(built_pdf, output_pdf)
            try:
                from pypdf import PdfReader
                result["pages"] = len(PdfReader(output_pdf).pages)
            except Exception as exc:
                log_suppressed(_logger, "Failed reading compiled PDF page count via pypdf", exc)
            if work_dir and os.path.isfile(built_aux):
                result["aux_path"] = built_aux
            result["passed"] = (
                result["returncode"] == 0
                and result["latex_errors"] == 0
                and result["undefined_refs"] == 0
                and result["undefined_cites"] == 0
            )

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
    air_gapped: bool = False,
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
        air_gapped=air_gapped,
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
    toc_entries_override: Optional[List[Dict[str, Any]]] = None,
    lof_entries_override: Optional[List[Dict[str, Any]]] = None,
    lot_entries_override: Optional[List[Dict[str, Any]]] = None,
    nomenclature_entries_override: Optional[List[Tuple[str, str]]] = None,
    static_toc_entries: bool = False,
) -> Dict[str, Any]:
    """Compile an Overleaf .zip, modular LaTeX directory, or standalone .tex into native .docx."""
    project: OverleafProject = load_overleaf_project(
        source_path=source_path,
        aux_path=aux_path,
        extra_bib=extra_bib,
    )

    expanded_preamble = _strip_xml_illegal_chars(
        expand_tex_inputs(
            project.preamble,
            os.path.dirname(project.main_tex),
            project.root_dir,
        )
    )
    sanitized_proj_body = _strip_xml_illegal_chars(project.expanded_body)
    full_for_layout = f"{expanded_preamble}\n\\begin{{document}}\n{sanitized_proj_body}\n\\end{{document}}"
    layout_geometry = extract_document_layout(full_for_layout)
    user_macros = extract_user_macros(expanded_preamble + "\n" + sanitized_proj_body)
    expanded_body = _strip_xml_illegal_chars(
        expand_user_macros(sanitized_proj_body, max_depth=8, macros=user_macros)
        if user_macros
        else sanitized_proj_body
    )
    tikz_preamble_extras = extract_tikz_preamble_extras(expanded_preamble)
    safe_title = _strip_xml_illegal_chars(title_override or project.title)
    safe_author = _strip_xml_illegal_chars(project.author)

    builder = DocxBuilder(
        title=safe_title,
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
        label_map = {k: _strip_xml_illegal_chars(v) for k, v in project.label_map.items()}
        nameref_map = {k: _strip_xml_illegal_chars(v) for k, v in project.nameref_map.items()}
        if user_macros:
            nameref_map = {
                k: _strip_xml_illegal_chars(expand_user_macros(v, max_depth=8, macros=user_macros))
                for k, v in nameref_map.items()
            }

        all_cited_keys: List[str] = []
        # Pre-seed `\nocite{...}` keys cleanly for standalone Consolidated References splits
        for _nm in re.finditer(r"\\nocite\{([^}]+)\}", project.expanded_body):
            raw_nk = _nm.group(1).strip()
            if raw_nk == "*":
                for bk in bib_db.keys():
                    if bk not in all_cited_keys:
                        all_cited_keys.append(bk)
            else:
                for nk in raw_nk.split(","):
                    nk_c = nk.strip()
                    if nk_c and nk_c not in all_cited_keys:
                        all_cited_keys.append(nk_c)
        segment_cited_keys: Optional[List[str]] = None

        # Optionally read exact page numbers (Roman i..N / Arabic 1..N) from .aux / .toc / .lof / .lot if present
        aux_page_map: Dict[str, str] = {}
        eff_aux = aux_path if (aux_path and os.path.isfile(aux_path)) else (os.path.splitext(project.main_tex)[0] + ".aux")
        if eff_aux and os.path.isfile(eff_aux):
            try:
                with open(eff_aux, "r", encoding="utf-8", errors="ignore") as fh_aux:
                    aux_txt = fh_aux.read()
                ap = 0
                while True:
                    idx_nl = aux_txt.find(r"\newlabel{", ap)
                    if idx_nl == -1:
                        break
                    k_arg, p1 = extract_balanced_arg(aux_txt, idx_nl + len(r"\newlabel"))
                    if k_arg is None:
                        ap = idx_nl + 9
                        continue
                    pay_arg, p2 = extract_balanced_arg(aux_txt, p1)
                    ap = p2 if pay_arg is not None else p1
                    if not pay_arg or k_arg.endswith("@cref"):
                        continue
                    f_vals: List[str] = []
                    fp = 0
                    while fp < len(pay_arg) and len(f_vals) < 2:
                        while fp < len(pay_arg) and pay_arg[fp].isspace():
                            fp += 1
                        if fp < len(pay_arg) and pay_arg[fp] == "{":
                            fv, fp = extract_balanced_arg(pay_arg, fp)
                            f_vals.append((fv or "").strip())
                        else:
                            break
                    if len(f_vals) >= 2 and f_vals[1]:
                        pg_clean = re.sub(r"\\relax\b", "", f_vals[1]).replace("{", "").replace("}", "").strip()
                        if pg_clean:
                            aux_page_map[k_arg.strip()] = pg_clean
            except OSError as exc:
                log_suppressed(_logger, f"Failed reading page numbers from .aux file {eff_aux!r}", exc)

        # Pre-populate LOF/LOT entries using short captions (\caption[Short]{Full} or concise first sentence)
        # so \listoffigures / \listoftables NEVER dump 200-word multi-sentence body legends into LOF/LOT.
        def _derive_lof_lot_from_elements() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
            der_lof: List[Dict[str, Any]] = []
            der_lot: List[Dict[str, Any]] = []
            d_app = False
            d_ch = 0
            d_ap = 0
            d_fig = 0
            d_tab = 0

            def _d_ch_s() -> str:
                if d_app and chapter_based:
                    return chr(ord("A") + max(0, d_ap - 1))
                return str(d_ch) if d_ch > 0 else ""

            for elm in elements:
                et = elm["type"]
                if et == "appendix":
                    d_app = True
                    d_ap = 0
                elif et == "heading" and elm.get("command") == "chapter" and not elm.get("starred"):
                    if d_app:
                        d_ap += 1
                    else:
                        d_ch += 1
                    d_fig = d_tab = 0
                elif et == "setcounter":
                    if elm.get("counter") == "figure":
                        d_fig = int(elm.get("value", 0))
                    elif elm.get("counter") == "table":
                        d_tab = int(elm.get("value", 0))
                    elif elm.get("counter") == "chapter":
                        if d_app:
                            d_ap = max(0, int(elm.get("value", 0)))
                        else:
                            d_ch = max(0, int(elm.get("value", 0)))
                elif et == "tikz" and elm.get("is_figure"):
                    d_fig += 1
                    tb_o = elm.get("tikz_block")
                    ec = elm.get("content", "")
                    raw_c = tb_o.raw_caption if isinstance(tb_o, TikzBlock) else ""
                    raw_sc = (
                        (tb_o.raw_short_caption or extract_latex_short_caption(ec))
                        if isinstance(tb_o, TikzBlock)
                        else extract_latex_short_caption(ec)
                    )
                    lbls = tb_o.labels if isinstance(tb_o, TikzBlock) else []
                    chs = _d_ch_s()
                    fnum = next((label_map[lb] for lb in lbls if lb in label_map), f"{chs}.{d_fig}" if chs else str(d_fig))
                    pg = next((aux_page_map[lb] for lb in lbls if lb in aux_page_map), "")
                    full_cc = clean_plain_text(raw_c, bib_db, None, label_map, nameref_map) if raw_c else ""
                    short_cc = clean_plain_text(raw_sc, bib_db, None, label_map, nameref_map) if raw_sc else full_cc
                    if short_cc:
                        use_tc = has_explicit_short_caption(ec) or (short_cc != full_cc)
                        der_lof.append({
                            "number": f"Figure {fnum}",
                            "caption": short_cc,
                            "short_caption": short_cc,
                            "page": pg,
                            "use_tc_field": use_tc,
                        })
                elif et == "figure":
                    d_fig += 1
                    ec = elm.get("content", "")
                    raw_c = extract_latex_caption(ec)
                    raw_sc = extract_latex_short_caption(ec)
                    pfb = strip_nested_subfloats(ec)
                    lbls = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", pfb)]
                    chs = _d_ch_s()
                    fnum = next((label_map[lb] for lb in lbls if lb in label_map), f"{chs}.{d_fig}" if chs else str(d_fig))
                    pg = next((aux_page_map[lb] for lb in lbls if lb in aux_page_map), "")
                    full_cc = clean_plain_text(raw_c, bib_db, None, label_map, nameref_map) if raw_c else ""
                    short_cc = clean_plain_text(raw_sc, bib_db, None, label_map, nameref_map) if raw_sc else full_cc
                    if short_cc:
                        use_tc = has_explicit_short_caption(ec) or (short_cc != full_cc)
                        der_lof.append({
                            "number": f"Figure {fnum}",
                            "caption": short_cc,
                            "short_caption": short_cc,
                            "page": pg,
                            "use_tc_field": use_tc,
                        })
                elif et == "table" and not elm.get("standalone_tabular"):
                    d_tab += 1
                    ec = elm.get("content", "")
                    raw_c = extract_latex_caption(ec)
                    raw_sc = extract_latex_short_caption(ec)
                    pfb = strip_nested_subfloats(ec)
                    lbls = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", pfb)]
                    chs = _d_ch_s()
                    tnum = next((label_map[lb] for lb in lbls if lb in label_map), f"{chs}.{d_tab}" if chs else str(d_tab))
                    pg = next((aux_page_map[lb] for lb in lbls if lb in aux_page_map), "")
                    full_cc = clean_plain_text(raw_c, bib_db, None, label_map, nameref_map) if raw_c else ""
                    short_cc = clean_plain_text(raw_sc, bib_db, None, label_map, nameref_map) if raw_sc else full_cc
                    if short_cc:
                        use_tc = has_explicit_short_caption(ec) or (short_cc != full_cc)
                        der_lot.append({
                            "number": f"Table {tnum}",
                            "caption": short_cc,
                            "short_caption": short_cc,
                            "page": pg,
                            "use_tc_field": use_tc,
                        })
            return der_lof, der_lot

        derived_lof, derived_lot = _derive_lof_lot_from_elements()

        def _merge_float_entries(derived: List[Dict[str, Any]], proj_entries: List[Dict[str, str]]) -> List[Dict[str, Any]]:
            if not derived:
                return [dict(e) for e in proj_entries]
            proj_by_num = {str(e.get("number") or "").strip(): e for e in proj_entries}
            merged: List[Dict[str, Any]] = []
            for idx_e, d_ent in enumerate(derived):
                ent = dict(d_ent)
                if not ent.get("page"):
                    p_match = proj_by_num.get(ent.get("number", "")) or (
                        proj_entries[idx_e] if idx_e < len(proj_entries) else None
                    )
                    if p_match and p_match.get("page"):
                        ent["page"] = str(p_match["page"])
                merged.append(ent)
            return merged

        effective_lof_entries = _merge_float_entries(derived_lof, project.lof_entries)
        effective_lot_entries = _merge_float_entries(derived_lot, project.lot_entries)

        # Enrich TOC entries with exact .aux page numbers (matching heading labels) when available
        effective_toc_entries: List[Dict[str, Any]] = [dict(e) for e in project.toc_entries]
        if aux_page_map and effective_toc_entries:
            heading_pages_by_title: Dict[str, str] = {}
            for elm in elements:
                if elm.get("type") == "heading":
                    h_lbls = elm.get("labels") or []
                    h_pg = next((aux_page_map[lb] for lb in h_lbls if lb in aux_page_map), "")
                    if h_pg:
                        h_clean = clean_plain_text(elm.get("title", ""), bib_db, None, label_map, nameref_map).strip()
                        if h_clean:
                            heading_pages_by_title[h_clean] = h_pg
            for t_ent in effective_toc_entries:
                if not t_ent.get("page"):
                    t_title = str(t_ent.get("title") or "").strip()
                    if t_title in heading_pages_by_title:
                        t_ent["page"] = heading_pages_by_title[t_title]

        if lof_entries_override is not None:
            effective_lof_entries = [dict(e) for e in lof_entries_override]
        if lot_entries_override is not None:
            effective_lot_entries = [dict(e) for e in lot_entries_override]
        if toc_entries_override is not None:
            effective_toc_entries = [dict(e) for e in toc_entries_override]

        thm_counters: Dict[str, int] = {}

        is_appendix = False
        ch_idx = 0
        app_idx = 0
        sec_idx = 0
        ssec_idx = 0
        sssec_idx = 0
        fig_idx = 0
        tab_idx = 0
        eq_idx = 0

        def _alpha_upper(idx_1based: int) -> str:
            n_val = max(1, int(idx_1based))
            chars: List[str] = []
            while n_val > 0:
                n_val -= 1
                chars.append(chr(ord("A") + (n_val % 26)))
                n_val //= 26
            return "".join(reversed(chars))

        def _cur_ch_str() -> str:
            if is_appendix and chapter_based:
                return _alpha_upper(max(1, app_idx))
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

            elif t == "maketitle":
                if safe_title:
                    builder.add_paragraph(
                        safe_title,
                        style="Title",
                        bib_db=bib_db,
                        cited_keys=step_keys,
                        label_map=label_map,
                        nameref_map=nameref_map,
                    )
                if safe_author:
                    builder.add_paragraph(
                        safe_author,
                        style="Subtitle",
                        bib_db=bib_db,
                        cited_keys=step_keys,
                        label_map=label_map,
                        nameref_map=nameref_map,
                    )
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

            elif t == "page_numbering":
                builder.apply_page_numbering(
                    fmt=el.get("fmt"),
                    start=el.get("start"),
                    suppress_first_page=bool(el.get("suppress_first_page", False)),
                )

            elif t == "setcounter":
                cnt = el.get("counter")
                raw_val = int(el.get("value", 0))
                if cnt == "figure":
                    fig_idx = raw_val
                elif cnt == "table":
                    tab_idx = raw_val
                elif cnt == "equation":
                    eq_idx = raw_val
                elif cnt == "chapter":
                    val = max(0, raw_val)
                    if is_appendix:
                        app_idx = val
                    else:
                        ch_idx = val

            elif t == "tableofcontents":
                builder.add_toc_section(
                    "Table of Contents",
                    effective_toc_entries,
                    static_entries=static_toc_entries,
                )

            elif t == "listoffigures":
                builder.add_toc_section(
                    "List of Figures",
                    effective_lof_entries,
                    static_entries=static_toc_entries,
                )

            elif t == "listoftables":
                builder.add_toc_section(
                    "List of Tables",
                    effective_lot_entries,
                    static_entries=static_toc_entries,
                )

            elif t == "printnomenclature":
                nom_list = (
                    list(nomenclature_entries_override)
                    if (nomenclature_entries_override is not None and not project.nomenclature_entries)
                    else project.nomenclature_entries
                )
                builder.add_nomenclature_table(
                    nom_list,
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
                            sec_lbl = _alpha_upper(max(1, sec_idx))
                            prefix = f"{sec_lbl}   "
                        else:
                            prefix = f"{ch_s}.{sec_idx}   " if ch_s else f"{sec_idx}   "
                elif cmd == "subsection":
                    lvl = 3 if chapter_based else 2
                    if not starred:
                        ssec_idx += 1
                        sssec_idx = 0
                        ch_s = _cur_ch_str()
                        sec_pfx = _alpha_upper(max(1, sec_idx)) if (not chapter_based and is_appendix) else str(sec_idx)
                        prefix = f"{ch_s}.{sec_idx}.{ssec_idx}   " if ch_s else f"{sec_pfx}.{ssec_idx}   "
                elif cmd == "subsubsection":
                    lvl = 4 if chapter_based else 3
                    if not starred:
                        sssec_idx += 1
                        ch_s = _cur_ch_str()
                        sec_pfx = _alpha_upper(max(1, sec_idx)) if (not chapter_based and is_appendix) else str(sec_idx)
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
                    header_row_count=tb.header_row_count,
                    diag_cells=tb.diag_cells,
                    short_caption=tb.raw_short_caption or tb.short_caption or None,
                )
                if tb.rows:
                    stats["tables"] += 1
                _merge_cited(step_keys)

            elif t == "equation":
                starred = bool(el.get("starred", False))
                eq_lbls = [m.group(1).strip() for m in re.finditer(r"\\label\{([^}]+)\}", c)]
                explicit_tag, _is_tag_star = extract_equation_tag(c)
                eq_num = None
                is_subeq = r"\begin{subequations}" in c
                if explicit_tag is not None:
                    eq_num = explicit_tag
                elif not starred:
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

            elif t == "abstract":
                builder.add_heading("Abstract", level=2 if chapter_based else 1)
                for para in re.split(r"\n\s*\n", c):
                    para_s = para.strip()
                    if para_s:
                        builder.add_paragraph(
                            para_s,
                            bib_db=bib_db,
                            cited_keys=step_keys,
                            label_map=label_map,
                            nameref_map=nameref_map,
                        )
                        _merge_cited(step_keys)

            elif t == "quote":
                for para in re.split(r"\n\s*\n", c):
                    para_s = para.strip()
                    if para_s:
                        builder.add_paragraph(
                            para_s,
                            style="CalloutQuote",
                            bib_db=bib_db,
                            cited_keys=step_keys,
                            label_map=label_map,
                            nameref_map=nameref_map,
                        )
                        _merge_cited(step_keys)

            elif t == "theorem_block":
                env_nm = str(el.get("env", "theorem")).strip()
                thm_starred = bool(el.get("starred", False))
                opt_title = (el.get("title") or "").strip()
                thm_lbls = list(el.get("labels") or [])
                if env_nm == "proof":
                    hdr_prefix = f"\\textit{{{opt_title or 'Proof'}.}} "
                else:
                    disp_name = env_nm.capitalize()
                    if not thm_starred:
                        thm_counters[env_nm] = thm_counters.get(env_nm, 0) + 1
                        num_s = str(thm_counters[env_nm])
                        title_part = f" ({opt_title})" if opt_title else ""
                        hdr_prefix = f"\\textbf{{{disp_name} {num_s}{title_part}.}} "
                    else:
                        title_part = f" ({opt_title})" if opt_title else ""
                        hdr_prefix = f"\\textbf{{{disp_name}{title_part}.}} "
                paras = [p.strip() for p in re.split(r"\n\s*\n", c) if p.strip()]
                for p_idx, para_s in enumerate(paras):
                    text_in = f"{hdr_prefix}{para_s}" if p_idx == 0 else para_s
                    if env_nm == "proof" and p_idx == len(paras) - 1:
                        text_in = f"{text_in} ∎"
                    builder.add_paragraph(
                        text_in,
                        style="CalloutQuote",
                        bib_db=bib_db,
                        cited_keys=step_keys,
                        label_map=label_map,
                        nameref_map=nameref_map,
                        labels=thm_lbls if p_idx == 0 else None,
                    )
                    _merge_cited(step_keys)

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
                # Strip \begin{minipage}[pos]{width} separately from zero-arg \end{...} so trailing {prose} is preserved
                cleaned_chunk = re.sub(
                    r"\\begin\{minipage\}(?:\[[^\]]*\])?(?:\{[^}]*\})?|"
                    r"\\(?:begin|end)\{(?:center|flushright|flushleft)\}|"
                    r"\\end\{minipage\}",
                    "",
                    c,
                )
                inc_pat = re.compile(r"\\includegraphics(?:\[([^\]]*)\])?\{([^}]+)\}")
                for para in re.split(r"\n\s*\n", cleaned_chunk):
                    para = para.strip()
                    if not para:
                        continue
                    inc_matches = list(inc_pat.finditer(para))
                    if inc_matches:
                        last_end = 0
                        for inc_m in inc_matches:
                            before_txt = para[last_end : inc_m.start()].strip()
                            if before_txt:
                                builder.add_paragraph(
                                    before_txt,
                                    bib_db=bib_db,
                                    cited_keys=step_keys,
                                    label_map=label_map,
                                    nameref_map=nameref_map,
                                )
                                _merge_cited(step_keys)
                            img_p = builder.resolve_figure_path(inc_m.group(2).strip(), inc_m.group(1) or "")
                            if img_p:
                                builder.add_image(img_p)
                                stats["figures"] += 1
                            last_end = inc_m.end()
                        tail_txt = para[last_end:].strip()
                        if tail_txt:
                            builder.add_paragraph(
                                tail_txt,
                                bib_db=bib_db,
                                cited_keys=step_keys,
                                label_map=label_map,
                                nameref_map=nameref_map,
                            )
                            _merge_cited(step_keys)
                        continue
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
            "toc_entries": effective_toc_entries,
            "lof_entries": effective_lof_entries,
            "lot_entries": effective_lot_entries,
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
    air_gapped: bool = False,
) -> Dict[str, Any]:
    """Compile a single Overleaf .zip / LaTeX project into BOTH PDF and DOCX and certify parity."""
    source_path = os.fspath(source_path)
    output_dir = os.fspath(output_dir)

    req_engine = (pdf_engine or "auto").strip().lower()
    if req_engine not in _VALID_PDF_ENGINES:
        raise ValueError(f"Unsupported pdf_engine {pdf_engine!r}. Choose from {_VALID_PDF_ENGINES}.")

    os.makedirs(output_dir, exist_ok=True)
    abs_output_dir = os.path.realpath(os.path.abspath(output_dir))
    if stem is not None:
        raw_stem = str(stem)
        if (
            "\x00" in raw_stem
            or "/" in raw_stem
            or "\\" in raw_stem
            or ".." in raw_stem
            or raw_stem.startswith(".")
            or os.path.isabs(raw_stem)
        ):
            raise ValueError(f"Unsafe output stem blocked (path traversal): {stem!r}")
        out_stem = re.sub(r"[^A-Za-z0-9._-]", "_", raw_stem).lstrip(".")
        if not out_stem:
            raise ValueError(f"Invalid empty/dot-only output stem: {stem!r}")
    else:
        norm_src = os.path.normpath(os.path.abspath(source_path))
        base_stem = os.path.splitext(os.path.basename(norm_src))[0]
        out_stem = re.sub(r"[^A-Za-z0-9._-]", "_", base_stem).lstrip(".") or "document"

    pdf_out = os.path.join(output_dir, f"{out_stem}.pdf")
    docx_out = os.path.join(output_dir, f"{out_stem}.docx")
    report_json = os.path.join(output_dir, f"{out_stem}_parity_report.json")
    for out_p in (pdf_out, docx_out, report_json):
        if not _is_within_root(out_p, abs_output_dir):
            raise ValueError(f"Output path escaped output_dir: {out_p!r}")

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
                air_gapped=air_gapped,
            )
        else:
            pdf_res = compile_overleaf_pdf(
                source_path,
                pdf_out,
                work_dir=build_tmp,
                timeout_sec=timeout_sec,
                allow_trusted_rc=allow_trusted_rc,
                pdf_engine=req_engine,
                air_gapped=air_gapped,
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
        if os.path.isfile(pdf_out) and os.path.getsize(pdf_out) > 200
        else {
            "passed": False,
            "pdf_engine_used": pdf_engine_used,
            "parity_tier": "text_only_fallback" if pdf_engine_used == "builtin" else "failed",
            "degraded_features": [],
            "certification_reason": "PDF compilation failed.",
            "layout_geometry": layout_geometry,
            "findings": ["PDF compilation failed"],
        }
    )

    parity_tier = parity_res.get("parity_tier") or (
        "text_only_fallback" if pdf_engine_used == "builtin" else "full"
    )
    degraded_features = list(parity_res.get("degraded_features") or [])
    if pdf_engine_used == "builtin":
        for feat in (pdf_res.get("degraded_features") or []):
            if feat not in degraded_features:
                degraded_features.append(feat)

    undef_refs = int(pdf_res.get("undefined_refs", 0) or 0)
    undef_cites = int(pdf_res.get("undefined_cites", 0) or 0)

    cert_reasons: List[str] = []
    if not pdf_res.get("passed"):
        if undef_refs > 0 or undef_cites > 0:
            cert_reasons.append(
                f"LaTeX PDF has unresolved diagnostics (undefined_refs={undef_refs}, undefined_cites={undef_cites})"
            )
        else:
            cert_reasons.append(pdf_res.get("error") or "PDF compilation did not pass")
    if undef_refs > 0 and not any("undefined_refs" in r for r in cert_reasons):
        cert_reasons.append(f"Undefined LaTeX references ({undef_refs})")
    if undef_cites > 0 and not any("undefined_cites" in r for r in cert_reasons):
        cert_reasons.append(f"Undefined LaTeX citations ({undef_cites})")
    if not docx_res.get("passed"):
        cert_reasons.append("DOCX compilation failed")
    if not openxml_res.get("passed"):
        cert_reasons.append("OpenXML ISO/IEC 29500 compliance audit failed")
    if pdf_engine_used == "builtin" and degraded_features:
        cert_reasons.append(
            parity_res.get("certification_reason")
            or f"Built-in PDF fallback degraded visual/structural fidelity ({', '.join(degraded_features)})"
        )
    elif not parity_res.get("passed"):
        cert_reasons.append(
            parity_res.get("certification_reason")
            or "; ".join((parity_res.get("findings") or [])[:2])
            or "PDF <-> DOCX parity audit failed"
        )

    is_certified = bool(
        pdf_res.get("passed")
        and docx_res.get("passed")
        and openxml_res.get("passed")
        and parity_res.get("passed")
        and undef_refs == 0
        and undef_cites == 0
        and not (pdf_engine_used == "builtin" and degraded_features)
    )
    certification_reason = (
        "Full visual and structural PDF <-> DOCX parity certified."
        if (is_certified and parity_tier != "text_only_fallback")
        else (
            "Text-only fallback parity verified (no images, tables, or OMML equations present)."
            if is_certified
            else "; ".join(cert_reasons)
        )
    )

    summary = {
        "source": os.path.abspath(source_path),
        "output_dir": os.path.abspath(output_dir),
        "pdf_engine_requested": req_engine,
        "pdf_engine_used": pdf_engine_used,
        "parity_tier": parity_tier,
        "degraded_features": degraded_features,
        "certification_reason": certification_reason,
        "layout_geometry": layout_geometry,
        "pdf_compile": pdf_res,
        "docx_build": docx_res,
        "openxml_audit": openxml_res,
        "parity_audit": parity_res,
        "certified": is_certified,
    }

    with open(report_json, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    summary["report_json"] = report_json
    return summary
