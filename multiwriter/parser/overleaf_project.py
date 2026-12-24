r"""
Multi-Writer — Typeset Studio: Multi-File LaTeX Project Loader & Zip-Bomb Guard
==============================================================================
Module:       multiwriter.parser.overleaf_project
Layer:        Dual-Engine Compiler — Typeset Studio Project Loader (`.tex`/`.zip`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`os`, `re`, `stat`, `zipfile`, `tempfile`,
              `dataclasses`); `multiwriter.parser.bib_resolver`

Purpose:
    Loads multi-file LaTeX `.zip` archives, directories, and standalone `.tex`
    files; expands nested `\input`/`\include` trees and `\afterpage` wrappers;
    collects bibliography, nomenclature, and graphics search paths; and
    resolves label/TOC/LOF/LOT metadata from `.aux` or AST.

Security & Rootless Invariants:
    - Hardens `.zip` extraction (`safe_extract_zip`) fail-closed against
      Zip-Slip traversal, symlink entries, excessive file counts, and both
      header-declared and streamed decompression-ratio Zip-Bombs.
    - Coerces all `os.PathLike` inputs cleanly via `os.fspath` and guards
      recursive `\input` expansion against cycles.

Key Exports:
    - `is_chapter_based_documentclass`, `parse_graphics_paths`,
      `OverleafProject`, `safe_extract_zip`, `find_main_tex`,
      `strip_latex_comments`, `unwrap_afterpage`, `expand_tex_inputs`,
      `extract_nomenclature`, `parse_aux_labels`, `build_ast_metadata`,
      `load_overleaf_project`
"""

import logging
import os
import re
import stat
import struct
import zipfile
import zlib
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Union

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
    _logger = get_logger("multiwriter.parser.overleaf_project")
except Exception:
    _logger = logging.getLogger("multiwriter.parser.overleaf_project")

    def log_suppressed(logger, context, exc, *, level=logging.DEBUG):
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)


def _is_within_root(candidate_path: str, root_dir: str) -> bool:
    """Return True iff `candidate_path` resolves (following symlinks) inside `root_dir`."""
    if not candidate_path or not root_dir or "\x00" in candidate_path:
        return False
    try:
        real_root = os.path.realpath(os.path.abspath(root_dir))
        real_cand = os.path.realpath(os.path.abspath(candidate_path))
        return os.path.commonpath([real_root, real_cand]) == real_root
    except (ValueError, OSError):
        return False

from multiwriter.parser.bib_resolver import (
    assign_year_disambiguation,
    clean_latex_accents,
    extract_balanced_arg,
    parse_bib_file,
)


_CHAPTER_DOCUMENTCLASSES = {
    "book", "report", "memoir", "scrbook", "scrreprt", "thesis", "tufte-book", "amsbook",
}


def is_chapter_based_documentclass(documentclass: str, body: str = "") -> bool:
    """Return True if the LaTeX document class uses \\chapter as level-1 headings."""
    dc = (documentclass or "").strip().lower()
    if dc in _CHAPTER_DOCUMENTCLASSES:
        return True
    if body and re.search(r"\\chapter(?:\*)?(?:\[[^\]]*\])?\s*\{", body):
        return True
    return False


def parse_graphics_paths(tex_text: str) -> List[str]:
    """Extract directories declared via `\\graphicspath{{dir1/}{dir2/}}`."""
    paths: List[str] = []
    if not tex_text:
        return paths
    pat = re.compile(r"\\graphicspath\s*\{")
    pos = 0
    n = len(tex_text)
    while pos < n:
        m = pat.search(tex_text, pos)
        if not m:
            break
        outer, end_pos = extract_balanced_arg(tex_text, m.end() - 1)
        if outer is None:
            pos = m.end()
            continue
        pos = end_pos
        i = 0
        olen = len(outer)
        while i < olen:
            while i < olen and outer[i].isspace():
                i += 1
            if i < olen and outer[i] == "{":
                gp, i = extract_balanced_arg(outer, i)
                if gp is not None:
                    gp_clean = gp.strip()
                    if gp_clean and gp_clean not in paths:
                        paths.append(gp_clean)
                else:
                    break
            else:
                i += 1
    return paths


@dataclass
class OverleafProject:
    """Normalized representation of an Overleaf / modular LaTeX project."""

    root_dir: str
    main_tex: str
    preamble: str
    raw_body: str
    expanded_body: str
    bib_files: List[str] = field(default_factory=list)
    bib_db: Dict[str, Dict[str, str]] = field(default_factory=dict)
    title: str = "Academic Manuscript"
    author: str = ""
    documentclass: str = "report"
    nomname: str = "Nomenclature"
    graphics_extensions: List[str] = field(default_factory=lambda: [".pdf", ".png", ".jpg", ".jpeg"])
    graphics_paths: List[str] = field(default_factory=list)
    nomenclature_entries: List[Tuple[str, str, str]] = field(default_factory=list)  # (sort_key, symbol, desc)
    label_map: Dict[str, str] = field(default_factory=dict)
    nameref_map: Dict[str, str] = field(default_factory=dict)
    toc_entries: List[Dict[str, str]] = field(default_factory=list)
    lof_entries: List[Dict[str, str]] = field(default_factory=list)
    lot_entries: List[Dict[str, str]] = field(default_factory=list)
    temp_dir: Optional[tempfile.TemporaryDirectory] = None

    def cleanup(self) -> None:
        if self.temp_dir is not None:
            self.temp_dir.cleanup()
            self.temp_dir = None


def safe_extract_zip(
    zip_path: Union[str, os.PathLike],
    target_dir: Union[str, os.PathLike],
    max_files: int = 5000,
    max_total_bytes: int = 512 * 1024 * 1024,
    max_member_bytes: int = 256 * 1024 * 1024,
    max_compression_ratio: float = 100.0,
) -> str:
    """Safely extract an Overleaf .zip archive, blocking Zip Slip, symlinks, and Zip Bombs."""
    zip_path = os.fspath(zip_path)
    target_dir = os.fspath(target_dir)
    target_abs = os.path.realpath(os.path.abspath(target_dir))
    os.makedirs(target_abs, exist_ok=True)

    ratio_min_bytes = 64 * 1024  # Enforce ratio check on members >= 64 KiB uncompressed
    chunk_size = 64 * 1024
    file_count = 0
    total_extracted = 0
    try:
        zip_file_size = max(1, os.path.getsize(zip_path))
    except OSError:
        zip_file_size = 1

    if not os.path.isfile(zip_path):
        raise FileNotFoundError(f"ZIP archive not found: {zip_path}")
    try:
        zf_ctx = zipfile.ZipFile(zip_path, "r")
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
        UnicodeDecodeError,
        EOFError,
        RuntimeError,
        NotImplementedError,
        struct.error,
        OSError,
    ) as bz_exc:
        raise ValueError(f"Invalid or corrupt ZIP archive: {bz_exc}") from bz_exc

    try:
        with zf_ctx as zf:
            try:
                infos = zf.infolist()
            except (
                zipfile.BadZipFile,
                zipfile.LargeZipFile,
                zlib.error,
                UnicodeDecodeError,
                EOFError,
                RuntimeError,
                NotImplementedError,
                struct.error,
                OSError,
            ) as dir_exc:
                raise ValueError(f"Invalid or corrupt ZIP archive directory: {dir_exc}") from dir_exc
            for info in infos:
                name = info.filename
                if not name or name.startswith("__MACOSX/") or name.endswith("/"):
                    continue

                # Block null bytes, backslashes, absolute paths, drive letters, and path traversal (Zip Slip)
                if (
                    "\x00" in name
                    or "\\" in name
                    or os.path.isabs(name)
                    or re.match(r"^[A-Za-z]:", name)
                    or ".." in name.split("/")
                ):
                    raise ValueError(f"Unsafe zip member path blocked: {name}")

                # Block symlinks packed inside zip archives
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise ValueError(f"Symlink member blocked in zip archive: {name}")

                file_count += 1
                if file_count > max_files:
                    raise ValueError(
                        f"Zip archive exceeds maximum file count limit ({max_files} files)."
                    )

                # Pre-flight Zip Bomb header checks (size and compression ratio)
                if info.file_size > max_member_bytes:
                    raise ValueError(
                        f"Zip member '{name}' exceeds maximum single-file size limit "
                        f"({info.file_size} > {max_member_bytes} bytes)."
                    )
                if total_extracted + info.file_size > max_total_bytes:
                    raise ValueError(
                        f"Zip archive exceeds maximum total uncompressed size limit "
                        f"({max_total_bytes} bytes)."
                    )
                if info.compress_type != zipfile.ZIP_STORED:
                    if info.compress_size == 0 and info.file_size > 0:
                        raise ValueError(f"Suspicious zero compressed size for non-empty zip member: {name}")
                    if info.file_size >= ratio_min_bytes and info.compress_size > 0:
                        declared_ratio = info.file_size / float(info.compress_size)
                        if declared_ratio > max_compression_ratio:
                            raise ValueError(
                                f"Zip Bomb suspected in '{name}': compression ratio "
                                f"{declared_ratio:.1f}x exceeds limit {max_compression_ratio:.1f}x."
                            )

                dest = os.path.abspath(os.path.join(target_abs, name))
                if not (dest == target_abs or dest.startswith(target_abs + os.sep)):
                    raise ValueError(f"Unsafe zip member path blocked: {name}")

                # Check every existing ancestor and the destination itself for symlinks BEFORE creating/writing
                rel_parts = [p for p in os.path.relpath(dest, target_abs).split(os.sep) if p and p != "."]
                walk_p = target_abs
                for part in rel_parts:
                    walk_p = os.path.join(walk_p, part)
                    if os.path.islink(walk_p):
                        raise ValueError(f"Unsafe destination symlink blocked: {name}")

                os.makedirs(os.path.dirname(dest), exist_ok=True)
                real_parent = os.path.realpath(os.path.dirname(dest))
                if not (real_parent == target_abs or real_parent.startswith(target_abs + os.sep)):
                    raise ValueError(f"Unsafe symlink destination blocked: {name}")
                if os.path.islink(dest):
                    raise ValueError(f"Unsafe destination symlink blocked: {name}")
                real_dest = os.path.realpath(dest)
                if not (real_dest == target_abs or real_dest.startswith(target_abs + os.sep)):
                    raise ValueError(f"Unsafe symlink destination blocked: {name}")

                # Stream-extract while enforcing real decompressed byte and ratio limits (O_NOFOLLOW against TOCTOU)
                member_bytes = 0
                open_flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                try:
                    fd = os.open(dest, open_flags, 0o644)
                    with zf.open(info, "r") as src, os.fdopen(fd, "wb") as dst:
                        while True:
                            chunk = src.read(chunk_size)
                            if not chunk:
                                break
                            member_bytes += len(chunk)
                            total_extracted += len(chunk)
                            if member_bytes > max_member_bytes:
                                raise ValueError(
                                    f"Zip member '{name}' decompressed beyond max_member_bytes ({max_member_bytes})."
                                )
                            if total_extracted > max_total_bytes:
                                raise ValueError(
                                    f"Zip archive decompressed beyond max_total_bytes ({max_total_bytes})."
                                )
                            if (
                                info.compress_type != zipfile.ZIP_STORED
                                and member_bytes >= ratio_min_bytes
                                and info.compress_size > 0
                            ):
                                actual_ratio = member_bytes / float(info.compress_size)
                                if actual_ratio > max_compression_ratio:
                                    raise ValueError(
                                        f"Zip Bomb suspected while streaming '{name}': ratio "
                                        f"{actual_ratio:.1f}x exceeds limit {max_compression_ratio:.1f}x."
                                    )
                            if (
                                info.compress_type != zipfile.ZIP_STORED
                                and total_extracted >= ratio_min_bytes * 4
                                and total_extracted / float(zip_file_size) > max_compression_ratio
                            ):
                                raise ValueError(
                                    f"Zip Bomb suspected (aggregate archive ratio exceeds {max_compression_ratio:.1f}x)."
                                )
                            dst.write(chunk)
                except Exception:
                    if os.path.exists(dest) and not os.path.islink(dest):
                        try:
                            os.remove(dest)
                        except OSError as rm_exc:
                            log_suppressed(_logger, f"Failed removing partial zip extract {dest!r}", rm_exc)
                    raise
    except ValueError:
        raise
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
        UnicodeDecodeError,
        EOFError,
        RuntimeError,
        NotImplementedError,
        struct.error,
        OSError,
    ) as z_exc:
        raise ValueError(f"Invalid or corrupt ZIP archive: {z_exc}") from z_exc

    # If the zip had a single top-level wrapper folder containing main.tex, step into it
    entries = [e for e in os.listdir(target_abs) if not e.startswith(".")]
    if len(entries) == 1:
        sub = os.path.join(target_abs, entries[0])
        if os.path.isdir(sub) and any(
            f.endswith(".tex") for f in os.listdir(sub) if os.path.isfile(os.path.join(sub, f))
        ):
            return sub
    return target_abs


def find_main_tex(root_dir: str) -> str:
    """Locate the root LaTeX entrypoint (`main.tex` or first file with `\\begin{document}`)."""
    direct = os.path.join(root_dir, "main.tex")
    if os.path.isfile(direct):
        return direct

    candidates: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = [d for d in sorted(dirnames) if not d.startswith(".") and d != "__MACOSX"]
        for fn in sorted(filenames):
            if fn.endswith(".tex"):
                candidates.append(os.path.join(dirpath, fn))

    for cand in candidates:
        try:
            with open(cand, "r", encoding="utf-8", errors="ignore") as fh:
                if r"\begin{document}" in fh.read():
                    return cand
        except OSError:
            continue

    if candidates:
        return candidates[0]
    raise FileNotFoundError(f"No .tex entrypoint found in: {root_dir}")


_OP_VERBATIM_BEGIN_RE = re.compile(r"\\begin\{(verbatim\*?|lstlisting\*?|minted\*?)\}")
_OP_INLINE_VERB_RE = re.compile(r"\\verb\*?(.)")
_OP_URL_CMD_RE = re.compile(r"\\(?:url|href|nolinkurl)(?![a-zA-Z])\s*")


def strip_latex_comments(text: str) -> str:
    """Strip `%` comments per line while preserving `\\%`, verbatim/code environments, `\\verb`, and `\\url`/`\\href`."""
    out_lines: List[str] = []
    active_verbatim_env: Optional[str] = None
    for line in text.splitlines():
        if active_verbatim_env is not None:
            out_lines.append(line)
            if f"\\end{{{active_verbatim_env}}}" in line:
                active_verbatim_env = None
            continue
        i = 0
        n = len(line)
        cut = n
        while i < n:
            if line[i] == "\\":
                m_vb = _OP_VERBATIM_BEGIN_RE.match(line, i)
                if m_vb:
                    env_name = m_vb.group(1)
                    end_tag = f"\\end{{{env_name}}}"
                    end_idx = line.find(end_tag, m_vb.end())
                    if end_idx != -1:
                        i = end_idx + len(end_tag)
                        continue
                    active_verbatim_env = env_name
                    break
                m_iv = _OP_INLINE_VERB_RE.match(line, i)
                if m_iv:
                    delim = m_iv.group(1)
                    end_d = line.find(delim, m_iv.end())
                    i = (end_d + 1) if end_d != -1 else n
                    continue
                m_u = _OP_URL_CMD_RE.match(line, i)
                if m_u and m_u.end() < n and line[m_u.end()] == "{":
                    _, end_u = extract_balanced_arg(line, m_u.end())
                    i = end_u if end_u > m_u.end() else (m_u.end() + 1)
                    continue
                i += 2
                continue
            if line[i] == "%":
                cut = i
                break
            i += 1
        out_lines.append(line[:cut])
    return "\n".join(out_lines)


def _strip_comment_environments(text: str) -> str:
    return re.sub(r"\\begin\{comment\}.*?\\end\{comment\}", "", text, flags=re.DOTALL)


def unwrap_afterpage(text: str) -> str:
    """Unwrap `\\afterpage{...}` wrappers so inner landscape/tables stay inline."""
    out = text
    search_pos = 0
    while search_pos < len(out):
        m = re.search(r"\\afterpage\s*\{", out[search_pos:])
        if not m:
            break
        abs_start = search_pos + m.start()
        brace_idx = search_pos + m.end() - 1
        inner, end_pos = extract_balanced_arg(out, brace_idx)
        if inner is None:
            search_pos = brace_idx + 1
            continue
        out = out[:abs_start] + "\n" + inner + "\n" + out[end_pos:]
        search_pos = abs_start
    return out


_MAX_EXPAND_TEX_CHARS = 10_000_000
_MAX_EXPAND_TEX_CALLS = 500


def expand_tex_inputs(
    tex_content: str,
    cur_dir: str,
    base_root: str,
    depth: int = 0,
    *,
    _active_stack: Optional[frozenset] = None,
    _budget: Optional[Dict[str, int]] = None,
) -> str:
    """Recursively expand `\\input{...}` and `\\include{...}` directives safely within `base_root`.

    Enforces ancestor-cycle detection (`_active_stack`) and cumulative expansion/character budgets
    to defeat circular and diamond-DAG TeX inclusion bombs.
    """
    if depth > 12:
        return tex_content

    active_stack = _active_stack if _active_stack is not None else frozenset()
    budget = (
        _budget
        if _budget is not None
        else {"chars": len(tex_content or ""), "calls": 0}
    )

    cleaned = _strip_comment_environments(strip_latex_comments(tex_content))

    def _replace_cmd(match: re.Match) -> str:
        cmd = match.group(1)
        rel_path = match.group(2).strip()
        if not rel_path or rel_path.startswith("\\") or rel_path.startswith("#"):
            return ""
        if "\x00" in rel_path:
            _logger.warning("Blocked TeX %s containing NUL byte: %r", cmd, rel_path)
            return ""
        if budget["calls"] >= _MAX_EXPAND_TEX_CALLS or budget["chars"] >= _MAX_EXPAND_TEX_CHARS:
            _logger.warning(
                "TeX \\%s expansion halted at safety budget (calls=%d, chars=%d)",
                cmd,
                budget["calls"],
                budget["chars"],
            )
            return ""

        # Reject drive-letter / absolute paths outside project root immediately
        if os.path.isabs(rel_path) or re.match(r"^[A-Za-z]:", rel_path):
            if not _is_within_root(rel_path, base_root):
                _logger.warning(
                    "Blocked out-of-root absolute TeX \\%s path (LFI protection): %r",
                    cmd,
                    rel_path,
                )
                return ""
            candidates = [rel_path, rel_path + ".tex"]
        else:
            candidates = [
                os.path.join(cur_dir, rel_path),
                os.path.join(base_root, rel_path),
                os.path.join(cur_dir, rel_path + ".tex"),
                os.path.join(base_root, rel_path + ".tex"),
            ]

        blocked_escape = False
        for cand in candidates:
            if not _is_within_root(cand, base_root):
                blocked_escape = True
                continue
            if os.path.isfile(cand):
                cand_real = os.path.realpath(os.path.abspath(cand))
                if cand_real in active_stack:
                    _logger.warning(
                        "Blocked circular TeX \\%s cycle: %r",
                        cmd,
                        rel_path,
                    )
                    return ""
                budget["calls"] += 1
                with open(cand, "r", encoding="utf-8", errors="ignore") as fh:
                    sub = fh.read(_MAX_EXPAND_TEX_CHARS)
                if budget["chars"] + len(sub) > _MAX_EXPAND_TEX_CHARS:
                    _logger.warning(
                        "Blocked TeX \\%s diamond/size blowup exceeding %d chars: %r",
                        cmd,
                        _MAX_EXPAND_TEX_CHARS,
                        rel_path,
                    )
                    return ""
                budget["chars"] += len(sub)
                expanded = expand_tex_inputs(
                    sub,
                    os.path.dirname(cand),
                    base_root,
                    depth + 1,
                    _active_stack=active_stack | {cand_real},
                    _budget=budget,
                )
                if cmd == "include":
                    return f"\n\\clearpage\n{expanded}\n\\clearpage\n"
                return f"\n{expanded}\n"
        if blocked_escape:
            _logger.warning(
                "Blocked out-of-root TeX \\%s path outside project root (LFI protection): %r",
                cmd,
                rel_path,
            )
        return ""

    pat = re.compile(r"\\(input|include)\s*\{([^}]+)\}")
    expanded = pat.sub(_replace_cmd, cleaned)
    return unwrap_afterpage(expanded)


def extract_nomenclature(expanded_tex: str) -> Tuple[List[Tuple[str, str, str]], str]:
    """Collect all `\\nomenclature[opt]{sym}{desc}` entries and strip them from body."""
    entries: List[Tuple[str, str, str]] = []
    out_parts: List[str] = []
    pos = 0
    n = len(expanded_tex)
    pat = re.compile(r"\\nomenclature(?:\[([^\]]*)\])?\s*\{")

    while pos < n:
        m = pat.search(expanded_tex, pos)
        if not m:
            out_parts.append(expanded_tex[pos:])
            break
        out_parts.append(expanded_tex[pos : m.start()])
        opt_sort = (m.group(1) or "").strip()
        sym, after_sym = extract_balanced_arg(expanded_tex, m.end() - 1)
        if sym is None:
            pos = m.end()
            continue
        cur = after_sym
        while cur < n and expanded_tex[cur].isspace():
            cur += 1
        desc, after_desc = extract_balanced_arg(expanded_tex, cur)
        if desc is None:
            pos = after_sym
            continue
        sort_k = (opt_sort or re.sub(r"[^A-Za-z0-9]+", "", sym)).lower()
        entries.append((sort_k, sym.strip(), desc.strip()))
        pos = after_desc

    seen = set()
    unique_entries: List[Tuple[str, str, str]] = []
    for sk, sym, desc in sorted(entries, key=lambda x: (x[0], x[1].lower())):
        key = (sym.strip(), desc.strip())
        if key not in seen:
            seen.add(key)
            unique_entries.append((sk, sym, desc))

    return unique_entries, "".join(out_parts)


def parse_aux_labels(aux_path: str) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Parse LaTeX `.aux` (and any `\\@input{sub.aux}`) into `(label_num_map, nameref_map)`."""
    label_map: Dict[str, str] = {}
    nameref_map: Dict[str, str] = {}
    if not aux_path or not os.path.isfile(aux_path):
        return label_map, nameref_map

    visited = set()
    aux_root = os.path.dirname(os.path.abspath(aux_path))

    def _walk(path: str) -> None:
        if not _is_within_root(path, aux_root):
            _logger.warning("Blocked out-of-root .aux \\@input path: %r", path)
            return
        ap = os.path.realpath(os.path.abspath(path))
        if ap in visited or not os.path.isfile(ap):
            return
        visited.add(ap)
        base = os.path.dirname(ap)
        with open(ap, "r", encoding="utf-8", errors="ignore") as fh:
            txt = fh.read()

        for m_in in re.finditer(r"\\@input\{([^}]+)\}", txt):
            sub_aux = os.path.join(base, m_in.group(1).strip())
            _walk(sub_aux)

        pos = 0
        while True:
            idx = txt.find(r"\newlabel{", pos)
            if idx == -1:
                break
            key, p1 = extract_balanced_arg(txt, idx + len(r"\newlabel"))
            if key is None:
                pos = idx + 9
                continue
            payload, p2 = extract_balanced_arg(txt, p1)
            if payload is None:
                pos = p1
                continue
            pos = p2
            if key.endswith("@cref"):
                continue
            fields: List[str] = []
            fp = 0
            while fp < len(payload) and len(fields) < 4:
                while fp < len(payload) and payload[fp].isspace():
                    fp += 1
                if fp < len(payload) and payload[fp] == "{":
                    fval, fp = extract_balanced_arg(payload, fp)
                    fields.append(fval or "")
                else:
                    break
            if fields:
                num_clean = fields[0].strip()
                num_clean = re.sub(r"\\relax\b", "", num_clean).replace("{", "").replace("}", "").strip()
                if num_clean:
                    label_map[key.strip()] = num_clean
            if len(fields) >= 3 and fields[2].strip():
                title_clean = re.sub(r"\\(?:texorpdfstring)\{[^}]*\}\{([^}]*)\}", r"\1", fields[2])
                title_clean = re.sub(r"\\[a-zA-Z]+\*?", "", title_clean).replace("{", "").replace("}", "").strip()
                if title_clean:
                    nameref_map[key.strip()] = title_clean

    _walk(aux_path)
    return label_map, nameref_map


def _clean_heading_for_toc(raw: str) -> str:
    s = raw
    s = re.sub(r"\\texorpdfstring\{((?:[^{}]|\{[^{}]*\})*)\}\{([^{}]*)\}", r"\2", s)
    s = clean_latex_accents(s)
    s = re.sub(r"\\(?:code|texttt|textbf|textit|emph|mbox|enquote)\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", s)
    s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", s)
    s = s.replace("{", "").replace("}", "").replace("~", " ").replace("$", "")
    return re.sub(r"\s+", " ", s).strip()


def _find_matching_env_end_pos(content: str, env_name: str, search_start: int) -> int:
    open_tag = f"\\begin{{{env_name}}}"
    close_tag = f"\\end{{{env_name}}}"
    depth = 1
    pos = search_start
    n = len(content)
    while pos < n and depth > 0:
        next_open = content.find(open_tag, pos)
        next_close = content.find(close_tag, pos)
        if next_close == -1:
            return -1
        if next_open != -1 and next_open < next_close:
            depth += 1
            pos = next_open + len(open_tag)
        else:
            depth -= 1
            if depth == 0:
                return next_close + len(close_tag)
            pos = next_close + len(close_tag)
    return -1


def _strip_subfloats_for_parent(block: str) -> Tuple[str, List[str]]:
    """Strip nested subfigure/subtable blocks and return `(parent_only_block, subfloat_blocks)`."""
    sub_blocks: List[str] = []
    out_parts: List[str] = []
    pat = re.compile(r"\\begin\{(subfigure\*?|subtable\*?)\}")
    pos = 0
    n = len(block)
    while pos < n:
        m = pat.search(block, pos)
        if not m:
            out_parts.append(block[pos:])
            break
        out_parts.append(block[pos : m.start()])
        env = m.group(1)
        end_pos = _find_matching_env_end_pos(block, env, m.end())
        if end_pos == -1:
            out_parts.append(block[m.start() :])
            break
        sub_blocks.append(block[m.start() : end_pos])
        pos = end_pos
    return "".join(out_parts), sub_blocks


def build_ast_metadata(
    expanded_tex: str,
    documentclass: str = "report",
) -> Tuple[Dict[str, str], Dict[str, str], List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, str]]]:
    """Compute fallback `(label_map, nameref_map, toc, lof, lot)` directly from LaTeX source."""
    label_map: Dict[str, str] = {}
    nameref_map: Dict[str, str] = {}
    toc: List[Dict[str, str]] = []
    lof: List[Dict[str, str]] = []
    lot: List[Dict[str, str]] = []

    chapter_based = is_chapter_based_documentclass(documentclass, expanded_tex)

    is_appendix = False
    ch_idx = 0
    app_idx = 0
    sec_idx = 0
    ssec_idx = 0
    sssec_idx = 0
    fig_idx = 0
    tab_idx = 0
    eq_idx = 0
    lst_idx = 0

    def _alpha_counter(idx_1based: int, *, upper: bool = True) -> str:
        n_val = max(1, int(idx_1based))
        base_ord = ord("A") if upper else ord("a")
        chars: List[str] = []
        while n_val > 0:
            n_val -= 1
            chars.append(chr(base_ord + (n_val % 26)))
            n_val //= 26
        return "".join(reversed(chars))

    def _cur_ch() -> str:
        if is_appendix:
            return _alpha_counter(max(1, app_idx), upper=True)
        return str(ch_idx) if ch_idx > 0 else ""

    pat = re.compile(
        r"\\appendix(?![a-zA-Z])|"
        r"\\setcounter\{(figure|table|equation)\}\{(-?\d+)\}|"
        r"\\(chapter|section|subsection|subsubsection)(\*?)(?=\s*[\[\{])|"
        r"\\begin\{(figure|sidewaysfigure|wrapfigure|table|sidewaystable|wraptable|longtable|xltabular|subequations|equation|align|gather|multline|flalign|eqnarray|alignat|lstlisting)(\*?)\}|"
        r"\\label\{([^}]+)\}",
        re.DOTALL,
    )

    last_target_num = ""
    last_target_title = ""
    pos = 0
    n = len(expanded_tex)

    while pos < n:
        m = pat.search(expanded_tex, pos)
        if not m:
            break
        tok = m.group(0)

        if tok.startswith(r"\appendix"):
            is_appendix = True
            app_idx = 0
            sec_idx = ssec_idx = sssec_idx = 0
            pos = m.end()
            continue

        if m.group(1):  # \setcounter
            cnt_name = m.group(1)
            cnt_val = max(0, int(m.group(2)))
            if cnt_name == "figure":
                fig_idx = cnt_val
            elif cnt_name == "table":
                tab_idx = cnt_val
            elif cnt_name == "equation":
                eq_idx = cnt_val
            pos = m.end()
            continue

        if m.group(3):  # Heading
            cmd = m.group(3)
            starred = bool(m.group(4))
            cur_h = m.end()
            while cur_h < n and expanded_tex[cur_h].isspace():
                cur_h += 1
            if cur_h < n and expanded_tex[cur_h] == "[":
                opt_val, next_h = extract_balanced_arg(expanded_tex, cur_h, "[", "]")
                if opt_val is not None and next_h > cur_h:
                    cur_h = next_h
            while cur_h < n and expanded_tex[cur_h].isspace():
                cur_h += 1
            if cur_h >= n or expanded_tex[cur_h] != "{":
                pos = m.end()
                continue
            title_raw, end_pos = extract_balanced_arg(expanded_tex, cur_h)
            title_clean = _clean_heading_for_toc(title_raw or "")
            pos = end_pos if title_raw is not None else cur_h + 1

            if cmd == "chapter":
                if not starred:
                    if is_appendix:
                        app_idx += 1
                    else:
                        ch_idx += 1
                    sec_idx = ssec_idx = sssec_idx = 0
                    fig_idx = tab_idx = eq_idx = lst_idx = 0
                    ch_str = _cur_ch()
                    last_target_num = ch_str
                    last_target_title = title_clean
                    prefix = f"Appendix {ch_str}" if is_appendix else f"Chapter {ch_str}"
                    toc.append({"level": "1", "number": prefix, "title": title_clean})
                else:
                    last_target_num = ""
                    last_target_title = title_clean
                    toc.append({"level": "1", "number": "", "title": title_clean})
            elif cmd == "section":
                toc_lvl = "2" if chapter_based else "1"
                if not starred:
                    sec_idx += 1
                    ssec_idx = sssec_idx = 0
                    ch_str = _cur_ch()
                    if not chapter_based and is_appendix:
                        num = _alpha_counter(max(1, sec_idx), upper=True)
                    else:
                        num = f"{ch_str}.{sec_idx}" if ch_str else str(sec_idx)
                    last_target_num = num
                    last_target_title = title_clean
                    toc.append({"level": toc_lvl, "number": num, "title": title_clean})
                else:
                    last_target_title = title_clean
                    if not chapter_based:
                        toc.append({"level": toc_lvl, "number": "", "title": title_clean})
            elif cmd == "subsection":
                toc_lvl = "3" if chapter_based else "2"
                if not starred:
                    ssec_idx += 1
                    sssec_idx = 0
                    ch_str = _cur_ch()
                    sec_prefix = _alpha_counter(max(1, sec_idx), upper=True) if (not chapter_based and is_appendix) else str(sec_idx)
                    num = f"{ch_str}.{sec_idx}.{ssec_idx}" if ch_str else f"{sec_prefix}.{ssec_idx}"
                    last_target_num = num
                    last_target_title = title_clean
                    toc.append({"level": toc_lvl, "number": num, "title": title_clean})
            elif cmd == "subsubsection":
                toc_lvl = "4" if chapter_based else "3"
                if not starred:
                    sssec_idx += 1
                    ch_str = _cur_ch()
                    sec_prefix = _alpha_counter(max(1, sec_idx), upper=True) if (not chapter_based and is_appendix) else str(sec_idx)
                    num = (
                        f"{ch_str}.{sec_idx}.{ssec_idx}.{sssec_idx}"
                        if ch_str
                        else f"{sec_prefix}.{ssec_idx}.{sssec_idx}"
                    )
                    last_target_num = num
                    last_target_title = title_clean
                    if not chapter_based:
                        toc.append({"level": toc_lvl, "number": num, "title": title_clean})
            continue

        if m.group(5):  # Environment
            env = m.group(5)
            starred = bool(m.group(6))
            full_env = f"{env}{'*' if starred else ''}"
            end_pos = _find_matching_env_end_pos(expanded_tex, full_env, m.end())
            if end_pos == -1:
                pos = m.end()
                continue
            block = expanded_tex[m.start() : end_pos]
            pos = end_pos

            ch_str = _cur_ch()
            parent_block, sub_blocks = _strip_subfloats_for_parent(block)
            parent_lbls = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", parent_block)]
            all_lbls = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", block)]

            # Extract parent caption strictly outside nested subfigure/subtable blocks
            cap_text = ""
            cap_m = re.search(r"\\caption(?:\[([^\]]*)\])?\s*\{", parent_block)
            if cap_m:
                if cap_m.group(1) and cap_m.group(1).strip():
                    cap_text = _clean_heading_for_toc(cap_m.group(1))
                else:
                    c_inner, _ = extract_balanced_arg(parent_block, cap_m.end() - 1)
                    cap_text = _clean_heading_for_toc(c_inner or "")

            if env in ("figure", "sidewaysfigure", "wrapfigure"):
                # Note: figure* / sidewaysfigure* are two-column NUMBERED floats in LaTeX
                fig_idx += 1
                num = f"{ch_str}.{fig_idx}" if ch_str else str(fig_idx)
                for lb in parent_lbls:
                    label_map[lb] = num
                    nameref_map[lb] = cap_text
                for sub_i, sblk in enumerate(sub_blocks):
                    sub_num = f"{num}{_alpha_counter(sub_i + 1, upper=False)}"
                    sub_cap = ""
                    scm = re.search(r"\\caption(?:\[([^\]]*)\])?\s*\{", sblk)
                    if scm:
                        sc_in, _ = extract_balanced_arg(sblk, scm.end() - 1)
                        sub_cap = _clean_heading_for_toc(sc_in or "")
                    for slm in re.finditer(r"\\label\{([^}]+)\}", sblk):
                        slb = slm.group(1).strip()
                        label_map[slb] = sub_num
                        if sub_cap:
                            nameref_map[slb] = sub_cap
                if cap_text:
                    lof.append({"number": f"Figure {num}", "caption": cap_text})
            elif env in ("table", "sidewaystable", "wraptable", "longtable", "xltabular"):
                # Note: table* / sidewaystable* are two-column NUMBERED floats in LaTeX
                tab_idx += 1
                num = f"{ch_str}.{tab_idx}" if ch_str else str(tab_idx)
                for lb in parent_lbls:
                    label_map[lb] = num
                    nameref_map[lb] = cap_text
                for sub_i, sblk in enumerate(sub_blocks):
                    sub_num = f"{num}{_alpha_counter(sub_i + 1, upper=False)}"
                    for slm in re.finditer(r"\\label\{([^}]+)\}", sblk):
                        label_map[slm.group(1).strip()] = sub_num
                if cap_text:
                    lot.append({"number": f"Table {num}", "caption": cap_text})
            elif env == "subequations":
                eq_idx += 1
                base_num = f"{ch_str}.{eq_idx}" if ch_str else str(eq_idx)
                m_outer = re.search(r"^\\begin\{subequations\}\s*(?:\\label\{([^}]+)\})?", block)
                parent_lbl = m_outer.group(1).strip() if m_outer and m_outer.group(1) else None
                if parent_lbl:
                    label_map[parent_lbl] = base_num
                inner_lbls = [lb for lb in all_lbls if lb != parent_lbl]
                for idx_s, lb in enumerate(inner_lbls):
                    label_map[lb] = f"{base_num}{_alpha_counter(idx_s + 1, upper=False)}"
            elif env in ("equation", "align", "gather", "multline", "flalign", "eqnarray", "alignat"):
                if not starred:
                    eq_idx += 1
                    num = f"{ch_str}.{eq_idx}" if ch_str else str(eq_idx)
                    for lb in all_lbls:
                        label_map[lb] = num
            elif env == "lstlisting":
                opt_m = re.match(r"^\\begin\{lstlisting\}\[([^\]]*)\]", block, re.DOTALL)
                if opt_m:
                    lst_idx += 1
                    lst_num = f"{ch_str}.{lst_idx}" if ch_str else str(lst_idx)
                    for lm in re.finditer(r"label\s*=\s*\{?([^},\]]+)\}?", opt_m.group(1)):
                        label_map[lm.group(1).strip()] = lst_num
            continue

        if m.group(7):  # Standalone \label{...}
            lb = m.group(7).strip()
            if last_target_num and lb not in label_map:
                label_map[lb] = last_target_num
            if last_target_title and lb not in nameref_map:
                nameref_map[lb] = last_target_title
            pos = m.end()
            continue

        pos = m.end()

    return label_map, nameref_map, toc, lof, lot


def load_overleaf_project(
    source_path: Union[str, os.PathLike],
    work_dir: Optional[Union[str, os.PathLike]] = None,
    aux_path: Optional[Union[str, os.PathLike]] = None,
    extra_bib: Optional[Union[str, os.PathLike]] = None,
) -> OverleafProject:
    """Load an Overleaf `.zip`, modular LaTeX project directory, or standalone `.tex` file."""
    # Normalize pathlib.Path inputs once at the public boundary for downstream os.path calls
    source_path = os.fspath(source_path)
    if work_dir is not None:
        work_dir = os.fspath(work_dir)
    if aux_path is not None:
        aux_path = os.fspath(aux_path)
    if extra_bib is not None:
        extra_bib = os.fspath(extra_bib)
    if not os.path.exists(source_path):
        raise FileNotFoundError(f"Source path not found: {source_path}")

    temp_dir_obj: Optional[tempfile.TemporaryDirectory] = None
    if os.path.isfile(source_path) and source_path.lower().endswith(".zip"):
        if work_dir:
            root_dir = safe_extract_zip(source_path, work_dir)
        else:
            temp_dir_obj = tempfile.TemporaryDirectory(prefix="multiwriter_overleaf_")
            root_dir = safe_extract_zip(source_path, temp_dir_obj.name)
        main_tex = find_main_tex(root_dir)
    elif os.path.isdir(source_path):
        root_dir = os.path.abspath(source_path)
        main_tex = find_main_tex(root_dir)
    else:
        main_tex = os.path.abspath(source_path)
        root_dir = os.path.dirname(main_tex)

    with open(main_tex, "r", encoding="utf-8", errors="ignore") as fh:
        main_raw = fh.read()

    # Strip line comments BEFORE finding \begin{document}...\end{document} so commented lines cannot hijack split
    main_uncommented = strip_latex_comments(main_raw)
    doc_m = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", main_uncommented, flags=re.DOTALL)
    if doc_m:
        preamble = main_uncommented[: doc_m.start()]
        raw_body = doc_m.group(1)
    else:
        preamble = ""
        raw_body = main_uncommented

    dc_m = re.search(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}", preamble)
    documentclass = dc_m.group(1).strip() if dc_m else "report"

    title = ""
    pdftitle_m = re.search(r"pdftitle\s*=\s*\{([^}]+)\}", preamble)
    title_m = re.search(r"\\title\{([^}]+)\}", preamble)
    if pdftitle_m:
        title = clean_latex_accents(pdftitle_m.group(1)).strip()
    elif title_m:
        title = clean_latex_accents(title_m.group(1)).strip()

    author = ""
    pdfauth_m = re.search(r"pdfauthor\s*=\s*\{([^}]+)\}", preamble)
    auth_m = re.search(r"\\author\{([^}]+)\}", preamble)
    if pdfauth_m:
        author = clean_latex_accents(pdfauth_m.group(1)).strip()
    elif auth_m:
        author = clean_latex_accents(auth_m.group(1)).strip()

    ext_m = re.search(r"\\DeclareGraphicsExtensions\{([^}]+)\}", preamble)
    graphics_exts = (
        [e.strip() for e in ext_m.group(1).split(",") if e.strip()]
        if ext_m
        else [".pdf", ".png", ".jpg", ".jpeg"]
    )

    main_real = os.path.realpath(os.path.abspath(main_tex))
    expanded_body = expand_tex_inputs(
        raw_body,
        os.path.dirname(main_tex),
        root_dir,
        _active_stack=frozenset({main_real}),
    )
    graphics_paths = parse_graphics_paths(preamble + "\n" + expanded_body)

    if not title:
        up_m = re.search(r"\\MakeUppercase\{([^}]+)\}", expanded_body)
        if up_m:
            title = clean_latex_accents(up_m.group(1)).strip()
        else:
            title = os.path.splitext(os.path.basename(main_tex))[0]

    nomname_m = re.search(r"\\renewcommand\{\\nomname\}\{([^}]+)\}", expanded_body)
    nomname = nomname_m.group(1).strip() if nomname_m else "Nomenclature"

    nom_entries, expanded_body = extract_nomenclature(expanded_body)

    bib_files: List[str] = []
    for bm in re.finditer(r"\\addbibresource(?:\[[^\]]*\])?\{([^}]+)\}", preamble + "\n" + expanded_body):
        rel_bib = bm.group(1).strip()
        cand = os.path.join(root_dir, rel_bib)
        if not _is_within_root(cand, root_dir):
            _logger.warning("Blocked out-of-root \\addbibresource path: %r", rel_bib)
            continue
        if os.path.isfile(cand) and cand not in bib_files:
            bib_files.append(cand)
    for bm in re.finditer(r"\\bibliography\{([^}]+)\}", expanded_body):
        for bpart in bm.group(1).split(","):
            bname = bpart.strip()
            if not bname:
                continue
            if not bname.endswith(".bib"):
                bname += ".bib"
            cand = os.path.join(root_dir, bname)
            if not _is_within_root(cand, root_dir):
                _logger.warning("Blocked out-of-root \\bibliography path: %r", bname)
                continue
            if os.path.isfile(cand) and cand not in bib_files:
                bib_files.append(cand)
    if extra_bib and os.path.isfile(extra_bib) and extra_bib not in bib_files:
        bib_files.append(extra_bib)
    if not bib_files:
        default_bib = os.path.join(root_dir, "references.bib")
        if _is_within_root(default_bib, root_dir) and os.path.isfile(default_bib):
            bib_files.append(default_bib)

    bib_db: Dict[str, Dict[str, str]] = {}
    for bf in bib_files:
        bib_db.update(parse_bib_file(bf))
    if bib_db:
        assign_year_disambiguation(bib_db)

    label_map, nameref_map, toc, lof, lot = build_ast_metadata(expanded_body, documentclass=documentclass)
    if aux_path and os.path.isfile(aux_path):
        aux_labels, aux_namerefs = parse_aux_labels(aux_path)
        label_map.update(aux_labels)
        nameref_map.update(aux_namerefs)
    else:
        sibling_aux = os.path.splitext(main_tex)[0] + ".aux"
        if os.path.isfile(sibling_aux):
            aux_labels, aux_namerefs = parse_aux_labels(sibling_aux)
            label_map.update(aux_labels)
            nameref_map.update(aux_namerefs)

    return OverleafProject(
        root_dir=root_dir,
        main_tex=main_tex,
        preamble=preamble,
        raw_body=raw_body,
        expanded_body=expanded_body,
        bib_files=bib_files,
        bib_db=bib_db,
        title=title,
        author=author,
        documentclass=documentclass,
        nomname=nomname,
        graphics_extensions=graphics_exts,
        graphics_paths=graphics_paths,
        nomenclature_entries=nom_entries,
        label_map=label_map,
        nameref_map=nameref_map,
        toc_entries=toc,
        lof_entries=lof,
        lot_entries=lot,
        temp_dir=temp_dir_obj,
    )
