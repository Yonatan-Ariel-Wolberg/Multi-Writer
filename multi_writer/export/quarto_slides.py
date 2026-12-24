r"""
Multi-Writer — SlideCraft & LabBench: Executable Chunks, Beamer/HTML5 & Typst
==============================================================================
Module:       multi_writer.export.quarto_slides
Layer:        Exporters — SlideCraft / LabBench / Typeset Studio (`.typ`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`re`, `html`, `os`, `shutil`, `subprocess`, `sys`,
              `tempfile`); `multi_writer.core.recovery`,
              `multi_writer.utils.syntax_highlighter`

Purpose:
    Provides opt-in `{python}`/`{r}` executable code-chunk evaluation,
    SlideCraft LaTeX Beamer (`.tex`) and zero-CDN offline HTML5 presentation
    deck export (`SlideDeckExporter`), and clean-room Typst (`.typ`) document
    export (`TypstExporter`) with optional local `typst compile`.

Security & Rootless Invariants:
    - Fail-closed execution guard: `execute_code_chunks` defaults strictly to
      `allow_execute=False` and runs opted-in chunks only in an isolated temp
      directory (`MPLBACKEND=Agg`, `--vanilla`, bounded timeout, `shell=False`).
    - Auto-flags Beamer `[fragile]` code frames, produces zero-CDN HTML5
      slides, and persists Typst outputs atomically via SafeLedger.

Key Exports:
    - `ExecutedChunk`, `CodeChunkExecutionResult`, `execute_code_chunks`,
      `Slide`, `SlideDeckExporter`, `TypstExporter`
"""

from __future__ import annotations

import html
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write
from ..utils.syntax_highlighter import (
    build_latex_lstset_preamble,
    escape_latex_inline_code,
    format_inline_code_html,
    highlight_to_html,
    latex_listings_options,
)

_logger = get_logger("export.quarto_slides")

_DANGEROUS_TEX_PRIMITIVE_RE = re.compile(
    r"\\(?:immediate|write|write18|ShellEscape|input|include|openin|openout|read|"
    r"catcode|def|edef|gdef|xdef|let|csname|endcsname|directlua|luaexec|special|"
    r"newwrite|newread|closein|closeout|verbatiminput|lstinputlisting)\b",
    re.IGNORECASE,
)
_SAFE_BEAMER_THEME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SAFE_ASPECT_RATIO_RE = re.compile(r"^[0-9]{2,4}$")
_SAFE_ENV_KEYS = (
    "PATH",
    "HOME",
    "TMPDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "PYTHONPATH",
    "LD_LIBRARY_PATH",
    "R_HOME",
    "R_LIBS",
    "R_LIBS_USER",
    "R_LIBS_SITE",
    "SYSTEMROOT",
    "WINDIR",
)


def _iter_quarto_chunks(markdown_text: str) -> List[Dict[str, Any]]:
    """Linear-time, CRLF-safe scanner for fenced `{python}` and `{r}` code chunks."""
    text = (markdown_text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines(keepends=True)
    results: List[Dict[str, Any]] = []
    pos = 0
    i = 0
    n = len(lines)
    hdr_re = re.compile(r"^([ \t]*)(`{3,})\{\s*(python|r)\b([^}\n]*)\}[ \t]*\r?\n?$", re.IGNORECASE)
    while i < n:
        ln = lines[i]
        m = hdr_re.match(ln)
        if m:
            fence = m.group(2)
            lang = m.group(3).lower()
            header = m.group(4)
            start_off = pos
            j = i + 1
            end_pos = pos + len(ln)
            body_parts: List[str] = []
            close_re = re.compile(rf"^[ \t]*{re.escape(fence)}[ \t]*\r?\n?$")
            found_close = False
            while j < n:
                end_pos += len(lines[j])
                if close_re.match(lines[j]):
                    found_close = True
                    break
                body_parts.append(lines[j])
                j += 1
            if found_close:
                results.append({
                    "start": start_off,
                    "end": end_pos,
                    "raw": text[start_off:end_pos],
                    "lang": lang,
                    "header": header,
                    "body": "".join(body_parts),
                })
                pos = end_pos
                i = j + 1
                continue
        pos += len(ln)
        i += 1
    return results


def _safe_backtick_fence(content: str) -> str:
    """Return a backtick fence strictly longer than any run of backticks inside `content`."""
    runs = re.findall(r"`+", content or "")
    max_run = max((len(r) for r in runs), default=0)
    return "`" * max(3, max_run + 1)


# ==============================================================================
# 1. Opt-In Executable Quarto / R Markdown Code Chunks
# ==============================================================================

_CHUNK_FENCE_RE = re.compile(
    r"(?m)^(?P<indent>[ \t]*)(?P<fence>`{3,})\{\s*(?P<lang>python|r)\b(?P<header>[^}\n]*)\}[ \t]*\n"
    r"(?P<body>.*?)"
    r"^[ \t]*(?P=fence)[ \t]*$",
    re.DOTALL | re.IGNORECASE,
)


@dataclass
class ExecutedChunk:
    index: int
    language: str
    code: str
    options: Dict[str, str] = field(default_factory=dict)
    executed: bool = False
    blocked: bool = False
    returncode: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    markdown_tables: List[str] = field(default_factory=list)
    figures: List[str] = field(default_factory=list)
    skipped_reason: str = ""


@dataclass
class CodeChunkExecutionResult:
    markdown: str
    executed: bool
    blocked: bool
    chunks: List[ExecutedChunk] = field(default_factory=list)
    figures: List[str] = field(default_factory=list)
    work_dir: Optional[str] = None

    def __str__(self) -> str:
        return self.markdown


def _parse_chunk_options(header: str, body: str) -> Tuple[Dict[str, str], str]:
    """Parses Quarto ``#| key: value`` YAML-style chunk options and header options."""
    opts: Dict[str, str] = {}
    for m in re.finditer(r"([a-zA-Z0-9_\-]+)\s*=\s*(\"[^\"]*\"|'[^']*'|[^,\s]+)", header or ""):
        opts[m.group(1).strip().lower()] = m.group(2).strip().strip("\"'")

    cleaned_lines: List[str] = []
    for line in body.splitlines():
        m_opt = re.match(r"^\s*#\|\s*([a-zA-Z0-9_\-]+)\s*:\s*(.+?)\s*$", line)
        if m_opt:
            opts[m_opt.group(1).strip().lower()] = m_opt.group(2).strip().strip("\"'")
        else:
            cleaned_lines.append(line)
    return opts, "\n".join(cleaned_lines)


def _split_stdout_tables_and_text(stdout: str) -> Tuple[List[str], List[str]]:
    """
    Separates Markdown pipe tables emitted on stdout from regular console output
    so tables render inline as native Markdown tables right below the chunk.
    """
    if not stdout.strip():
        return [], []
    lines = stdout.splitlines()
    tables: List[str] = []
    other_lines: List[str] = []

    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i].strip()
        if (
            ln.startswith("|")
            and ln.endswith("|")
            and i + 1 < n
            and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip())
        ):
            tbl_block = [lines[i], lines[i + 1]]
            i += 2
            while i < n and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                tbl_block.append(lines[i])
                i += 1
            tables.append("\n".join(tbl_block))
        else:
            other_lines.append(lines[i])
            i += 1

    text_chunks = ["\n".join(other_lines).strip()] if "\n".join(other_lines).strip() else []
    return tables, text_chunks


def _snapshot_figures(directory: str) -> Dict[str, float]:
    """Snapshots existing PNG/SVG image files and their mtimes in ``directory``."""
    snap: Dict[str, float] = {}
    if not os.path.isdir(directory):
        return snap
    for fname in sorted(os.listdir(directory)):
        if fname.lower().endswith((".png", ".svg")):
            fpath = os.path.join(directory, fname)
            if os.path.isfile(fpath):
                try:
                    snap[fpath] = os.path.getmtime(fpath)
                except OSError as exc:
                    log_suppressed(_logger, f"Could not stat figure snapshot {fpath}", exc)
    return snap


def execute_code_chunks(
    markdown_text: str,
    *,
    allow_execute: bool = False,
    work_dir: Optional[str] = None,
    timeout: int = 15,
) -> CodeChunkExecutionResult:
    """
    Parses fenced ``{python}`` and ``{r}`` Quarto/R Markdown chunks and — ONLY when
    ``allow_execute=True`` is explicitly passed — executes each chunk in an isolated
    working directory with a strict timeout, inserting stdout, Markdown tables, and
    generated PNG/SVG figures inline right below the chunk.

    Security Default: ``allow_execute=False`` NEVER spawns a subprocess and returns
    ``CodeChunkExecutionResult(markdown=markdown_text, executed=False, blocked=True, ...)``.
    """
    norm_text = (markdown_text or "").replace("\r\n", "\n").replace("\r", "\n")
    matches = _iter_quarto_chunks(norm_text)
    if not matches:
        return CodeChunkExecutionResult(
            markdown=markdown_text or "",
            executed=False,
            blocked=not allow_execute,
            chunks=[],
            figures=[],
            work_dir=work_dir,
        )

    # Fail-closed air-gapped security guard: refuse all subprocess execution unless explicitly opted in
    if not allow_execute:
        blocked_chunks: List[ExecutedChunk] = []
        for idx, m in enumerate(matches):
            lang = m["lang"]
            opts, code = _parse_chunk_options(m["header"], m["body"])
            blocked_chunks.append(
                ExecutedChunk(
                    index=idx,
                    language=lang,
                    code=code,
                    options=opts,
                    executed=False,
                    blocked=True,
                    skipped_reason="Execution blocked: pass allow_execute=True to opt in.",
                )
            )
        return CodeChunkExecutionResult(
            markdown=markdown_text,
            executed=False,
            blocked=True,
            chunks=blocked_chunks,
            figures=[],
            work_dir=work_dir,
        )

    # Prepare isolated execution workspace
    if work_dir:
        run_dir = os.path.abspath(work_dir)
        os.makedirs(run_dir, exist_ok=True)
    else:
        run_dir = tempfile.mkdtemp(prefix="mw_quarto_chunks_")

    # Reuse a persistent per-user Matplotlib cache so macOS/Windows don't rescan 400+ OS fonts on every chunk
    env_mpl = os.environ.get("MPLCONFIGDIR", "").strip()
    mpl_cache = ""
    if env_mpl and os.path.isdir(env_mpl) and os.access(env_mpl, os.W_OK):
        mpl_cache = env_mpl
    else:
        user_tag = str(os.getuid()) if hasattr(os, "getuid") else "user"
        shared_mpl = os.path.join(tempfile.gettempdir(), f"mw_quarto_mplconfig_{user_tag}")
        try:
            os.makedirs(shared_mpl, exist_ok=True)
            mpl_cache = shared_mpl
        except OSError:
            mpl_cache = os.path.join(run_dir, ".mplconfig")
            os.makedirs(mpl_cache, exist_ok=True)

    # Minimal environment allowlist: prevents leaking secrets/API keys while keeping headless Matplotlib/R working
    env: Dict[str, str] = {}
    for key in _SAFE_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    env["MPLBACKEND"] = "Agg"
    env["MPLCONFIGDIR"] = mpl_cache
    env["PYTHONIOENCODING"] = "utf-8"

    executed_chunks: List[ExecutedChunk] = []
    all_figures: List[str] = []
    out_parts: List[str] = []
    cursor = 0

    for idx, m in enumerate(matches):
        out_parts.append(norm_text[cursor:m["start"]])
        cursor = m["end"]

        lang = m["lang"]
        opts, code = _parse_chunk_options(m["header"], m["body"])
        echo_code = opts.get("echo", "true").lower() not in ("false", "0", "no")
        eval_chunk = opts.get("eval", "true").lower() not in ("false", "0", "no")
        raw_fig_cap = opts.get("fig-cap") or opts.get("fig.cap") or f"Chunk {idx + 1} Output Figure"
        fig_cap = re.sub(r"[\r\n]+", " ", str(raw_fig_cap)).replace("]", r"\]")

        chunk_rec = ExecutedChunk(index=idx, language=lang, code=code, options=opts)

        if not eval_chunk:
            chunk_rec.executed = False
            chunk_rec.skipped_reason = "Skipped by chunk option eval: false"
            executed_chunks.append(chunk_rec)
            if echo_code:
                out_parts.append(m["raw"].rstrip("\n"))
            continue

        # Snapshot PNG/SVG mtimes before and after execution so newly created or updated figures attach to this chunk
        before_figs = _snapshot_figures(run_dir)
        script_path = os.path.join(run_dir, f"_chunk_{idx}.{'py' if lang == 'python' else 'R'}")

        if lang == "python":
            fig_fmt = str(opts.get("fig-format") or opts.get("fig.format") or "svg").strip().lower().lstrip(".")
            if fig_fmt not in ("svg", "png"):
                fig_fmt = "svg"
            raw_fig_dpi = opts.get("fig-dpi") or opts.get("fig.dpi")
            fig_dpi = 600
            if raw_fig_dpi is not None:
                try:
                    parsed_dpi = int(round(float(str(raw_fig_dpi).strip())))
                    if 72 <= parsed_dpi <= 1200:
                        fig_dpi = parsed_dpi
                except (TypeError, ValueError, OverflowError) as exc:
                    log_suppressed(_logger, f"Invalid chunk fig-dpi {raw_fig_dpi!r}; defaulting to 600", exc)
            # Auto-save open matplotlib figures ONLY if user code imported matplotlib.pyplot
            # (avoids costly 15-25s cold font-cache scans on macOS/Windows for non-plotting chunks)
            wrapper = (
                "import os as _mw_os\n"
                "import sys as _mw_sys\n"
                "_mw_os.environ.setdefault('MPLBACKEND', 'Agg')\n"
                f"{code}\n"
                "if 'matplotlib.pyplot' in _mw_sys.modules:\n"
                "    try:\n"
                "        _mw_mpl = _mw_sys.modules.get('matplotlib')\n"
                "        _mw_plt = _mw_sys.modules['matplotlib.pyplot']\n"
                "        _mw_vec_rc = {'pdf.fonttype': 42, 'ps.fonttype': 42, 'svg.fonttype': 'none'}\n"
                "        for _mw_fi, _mw_fnum in enumerate(_mw_plt.get_fignums()):\n"
                "            _mw_fig = _mw_plt.figure(_mw_fnum)\n"
                f"            _mw_stem = 'chunk_{idx}_fig_' + str(_mw_fi + 1)\n"
                "            with _mw_mpl.rc_context(_mw_vec_rc):\n"
                f"                if {fig_fmt!r} == 'png':\n"
                f"                    _mw_fig.savefig(_mw_stem + '.png', format='png', dpi={fig_dpi}, bbox_inches='tight')\n"
                "                else:\n"
                "                    try:\n"
                "                        _mw_fig.savefig(_mw_stem + '.svg', format='svg', bbox_inches='tight')\n"
                "                    except Exception:\n"
                f"                        _mw_fig.savefig(_mw_stem + '.png', format='png', dpi={fig_dpi}, bbox_inches='tight')\n"
                "        _mw_plt.close('all')\n"
                "    except Exception as _mw_fig_exc:\n"
                "        _mw_sys.stderr.write('[figure-capture] ' + str(_mw_fig_exc) + '\\n')\n"
            )
            atomic_write(script_path, wrapper)
            cmd = [sys.executable, script_path]
        else:
            rscript_bin = shutil.which("Rscript")
            if not rscript_bin:
                chunk_rec.executed = False
                chunk_rec.returncode = -1
                chunk_rec.stderr = "Rscript executable not found on PATH."
                chunk_rec.skipped_reason = "Rscript unavailable"
                executed_chunks.append(chunk_rec)
                if echo_code:
                    out_parts.append(m["raw"].rstrip("\n"))
                out_parts.append(f"\n\n> **Chunk Error ({lang}):** Rscript executable not found on PATH.\n")
                continue
            # --vanilla isolates R execution from user .Rprofile/.Renviron side effects
            atomic_write(script_path, code + "\n")
            cmd = [rscript_bin, "--vanilla", script_path]

        try:
            proc = subprocess.run(
                cmd,
                cwd=run_dir,
                env=env,
                capture_output=True,
                text=True,
                timeout=max(1, int(timeout)),
            )
            chunk_rec.executed = True
            chunk_rec.returncode = proc.returncode
            chunk_rec.stdout = proc.stdout or ""
            chunk_rec.stderr = proc.stderr or ""
        except subprocess.TimeoutExpired:
            chunk_rec.executed = True
            chunk_rec.returncode = -1
            chunk_rec.stderr = f"Chunk timed out after {timeout}s."

        after_figs = _snapshot_figures(run_dir)
        new_figs = [
            fpath
            for fpath, mtime in sorted(after_figs.items())
            if fpath not in before_figs or mtime > before_figs[fpath]
        ]
        chunk_rec.figures = new_figs
        all_figures.extend(new_figs)

        tables, text_blocks = _split_stdout_tables_and_text(chunk_rec.stdout)
        chunk_rec.markdown_tables = tables
        executed_chunks.append(chunk_rec)

        rendered_pieces: List[str] = []
        if echo_code:
            rendered_pieces.append(m["raw"].rstrip("\n"))
        for tb in text_blocks:
            fence_out = _safe_backtick_fence(tb)
            rendered_pieces.append(f"{fence_out}text\n{tb}\n{fence_out}")
        for tbl in tables:
            rendered_pieces.append(tbl)
        for fig_path in new_figs:
            rel = os.path.relpath(fig_path, run_dir).replace("\\", "/")
            rendered_pieces.append(f"![{fig_cap}]({rel})")
        if chunk_rec.returncode not in (0, None) and chunk_rec.stderr.strip():
            err_txt = chunk_rec.stderr.strip()
            fence_err = _safe_backtick_fence(err_txt)
            rendered_pieces.append(f"{fence_err}text\n[stderr]\n{err_txt}\n{fence_err}")

        trailing_nl = "\n" if m["raw"].endswith("\n") else ""
        out_parts.append("\n\n".join(rendered_pieces) + trailing_nl)

    out_parts.append(norm_text[cursor:])
    return CodeChunkExecutionResult(
        markdown="".join(out_parts),
        executed=True,
        blocked=False,
        chunks=executed_chunks,
        figures=all_figures,
        work_dir=run_dir,
    )


# ==============================================================================
# 2. Multi-Format Slide Deck Exporter (LaTeX Beamer & Offline Reveal.js HTML5)
# ==============================================================================

@dataclass
class Slide:
    title: str
    body: str
    notes: str = ""
    index: int = 0


def _latex_escape_inline(text: str) -> str:
    """Escapes LaTeX special chars and dangerous primitives in plain prose while preserving safe $math$, citations, and formatting."""
    nonce = secrets.token_hex(4)
    math_slots: List[str] = []

    def _save_math(m: re.Match) -> str:
        raw_math = m.group(0)
        # Neutralize dangerous TeX I/O / shell-escape primitives even inside math spans
        if _DANGEROUS_TEX_PRIMITIVE_RE.search(raw_math):
            raw_math = _DANGEROUS_TEX_PRIMITIVE_RE.sub(lambda dm: r"\textbackslash " + dm.group(0)[1:], raw_math)
        idx = len(math_slots)
        math_slots.append(raw_math)
        return f"@@MWMATH{nonce}X{idx}@@"

    s = re.sub(r"\$\$.*?\$\$", _save_math, str(text or ""), flags=re.DOTALL)
    s = re.sub(r"(?<!\\)\$[^$\n]+?(?<!\\)\$", _save_math, s)

    # Protect generated and safe pre-existing LaTeX commands in nonced slots so surrounding
    # special characters (\, {, }, $, &, %, #, _, ^, ~) are ALWAYS escaped cleanly.
    inline_slots: List[str] = []

    def _protect(tex: str) -> str:
        idx = len(inline_slots)
        inline_slots.append(tex)
        return f"@@MWINL{nonce}X{idx}@@"

    # Inline code FIRST so *, _, %, &, $, [@...] inside backticks stay verbatim
    s = re.sub(r"`([^`]+)`", lambda m: _protect(f"\\texttt{{{escape_latex_inline_code(m.group(1))}}}"), s)

    # Convert Pandoc citations into protected \cite{...} tokens
    def _cite_repl(m: re.Match) -> str:
        keys = [re.sub(r"[^A-Za-z0-9_\-:.]", "", k.strip().lstrip("@")) for k in re.split(r"[;,]", m.group(1))]
        keys = [k for k in keys if k]
        return _protect(f"\\cite{{{', '.join(keys)}}}") if keys else m.group(0)

    s = re.sub(r"\[@([A-Za-z0-9_\-:.;, @]+)\]", _cite_repl, s)

    # Protect ONLY safe pre-existing inline LaTeX commands whose arguments contain NO nested backslashes/primitives
    s = re.sub(
        r"\\(?:cite|parencite|textcite|autocite|citep|citet|ref|eqref|autoref|cref|label|"
        r"url|textbf|textit|emph|texttt|textsc|footnote)\*?(?:\[[^\]\\]*\]){0,2}\{[^{}\\]*\}",
        lambda m: _protect(m.group(0)),
        s,
    )

    # Convert inline Markdown bold/italic into protected LaTeX tokens
    s = re.sub(r"\*\*(.+?)\*\*", lambda m: _protect(f"\\textbf{{{_escape_plain_tex(m.group(1))}}}"), s)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", lambda m: _protect(f"\\textit{{{_escape_plain_tex(m.group(1))}}}"), s)

    # Always escape ALL remaining LaTeX special characters (\, {, }, $, &, %, #, _, ^, ~) in prose
    s = _escape_plain_tex(s)

    for idx, val in enumerate(inline_slots):
        s = s.replace(f"@@MWINL{nonce}X{idx}@@", val)
    for idx, val in enumerate(math_slots):
        s = s.replace(f"@@MWMATH{nonce}X{idx}@@", val)
    return s


def _escape_plain_tex(text: str) -> str:
    """Escapes all 10 LaTeX special characters so untrusted prose cannot inject TeX primitives."""
    repl = {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "$": r"\$",
        "&": r"\&",
        "%": r"\%",
        "#": r"\#",
        "_": r"\_",
        "^": r"\textasciicircum{}",
        "~": r"\textasciitilde{}",
    }
    return "".join(repl.get(ch, ch) for ch in str(text or ""))


def _strip_yaml_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """Extracts simple key: value YAML frontmatter from top of a Markdown/Quarto document."""
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    m = re.match(r"^---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", norm, flags=re.DOTALL)
    if not m:
        return {}, norm
    block_lines = m.group(1).splitlines()
    # Guard against deleting Slide 1 when a slide deck begins with a horizontal rule '---'
    if not block_lines or any(ln.strip().startswith(("#", "-", "*", "```")) for ln in block_lines if ln.strip()):
        return {}, norm
    meta: Dict[str, str] = {}
    for line in block_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m_kv = re.match(r"^([A-Za-z][A-Za-z0-9_\- ]{0,40}):\s*(.*)$", line)
        if not m_kv:
            return {}, norm
        meta[m_kv.group(1).strip().lower()] = m_kv.group(2).strip().strip("\"'")
    if not meta:
        return {}, norm
    return meta, norm[m.end():]


def _extract_presenter_notes(slide_body: str) -> Tuple[str, str]:
    """Extracts Quarto ``::: {.notes} ... :::``, HTML ``<!-- notes: ... -->``, or ``Note:`` blocks."""
    notes_parts: List[str] = []
    body = slide_body

    def _cap_div(m: re.Match) -> str:
        notes_parts.append(m.group(1).strip())
        return ""

    body = re.sub(r":::\s*\{\.notes\}\s*\n(.*?)\n:::", _cap_div, body, flags=re.DOTALL)

    def _cap_comment(m: re.Match) -> str:
        notes_parts.append(m.group(1).strip())
        return ""

    body = re.sub(r"<!--\s*notes?\s*:\s*(.*?)-->", _cap_comment, body, flags=re.DOTALL | re.IGNORECASE)

    m_note = re.search(r"(?m)^Note:\s*(.*)$", body)
    if m_note:
        notes_parts.append(body[m_note.start() + 5:].strip())
        body = body[:m_note.start()].rstrip()

    return body.strip(), "\n\n".join(p for p in notes_parts if p)


class SlideDeckExporter:
    """
    Splits a Markdown, Quarto, or LaTeX manuscript into clean slides using the
    unified ``PptxExporter.markdown_to_slides()`` parser (with a safe pure-Python
    fallback if ``pptx_export`` is unavailable) so Beamer ``.tex``, offline
    Reveal.js HTML5, and PowerPoint ``.pptx`` share ONE consistent slide-break
    and speaker-notes parser.
    """

    @staticmethod
    def _normalize_body_for_unified_parser(body: str) -> str:
        """
        Pre-normalizes Quarto ``::: {.notes} ... :::`` speaker-note divs and
        LaTeX ``\\section{...}`` / ``\\subsection{...}`` headings outside fenced
        code blocks so ``PptxExporter.markdown_to_slides()`` parses Markdown,
        Quarto, and LaTeX slide decks identically.
        """
        lines = (body or "").splitlines()
        has_rule = False
        in_code = False
        code_fence = ""

        for line in lines:
            stripped = line.strip()
            m_fence = re.match(r"^(`{3,}|~{3,})", stripped)
            if m_fence:
                if not in_code:
                    in_code = True
                    code_fence = m_fence.group(1)
                elif stripped.startswith(code_fence[0] * len(code_fence)):
                    in_code = False
                    code_fence = ""
                continue
            if not in_code and re.fullmatch(r"-{3,}", stripped):
                has_rule = True
                break

        out: List[str] = []
        in_code = False
        code_fence = ""
        in_quarto_notes = False
        quarto_note_buf: List[str] = []
        chunk_has_content = False

        for line in lines:
            stripped = line.strip()
            m_fence = re.match(r"^(`{3,}|~{3,})", stripped)
            if not in_quarto_notes and m_fence:
                if not in_code:
                    in_code = True
                    code_fence = m_fence.group(1)
                elif stripped.startswith(code_fence[0] * len(code_fence)):
                    in_code = False
                    code_fence = ""
                out.append(line)
                chunk_has_content = True
                continue

            if in_code:
                out.append(line)
                chunk_has_content = True
                continue

            if in_quarto_notes:
                if stripped == ":::":
                    note_txt = "\n".join(quarto_note_buf).strip()
                    if note_txt:
                        out.append(f"<!-- notes: {note_txt} -->")
                    in_quarto_notes = False
                    quarto_note_buf = []
                else:
                    quarto_note_buf.append(line)
                continue

            if re.fullmatch(r":::\s*\{\.notes\}", stripped):
                in_quarto_notes = True
                quarto_note_buf = []
                continue

            if re.fullmatch(r"-{3,}", stripped):
                out.append("---")
                chunk_has_content = False
                continue

            m_sec = re.match(r"^\\(?:sub)?section\*?\{([^}]+)\}", stripped)
            if m_sec:
                if has_rule and chunk_has_content:
                    out.append("")
                    out.append("---")
                    out.append("")
                out.append(f"## {m_sec.group(1).strip()}")
                chunk_has_content = True
                continue

            m_h2 = re.match(r"^##\s+(.+)$", stripped)
            if m_h2:
                if has_rule and chunk_has_content:
                    out.append("")
                    out.append("---")
                    out.append("")
                out.append(line)
                chunk_has_content = True
                continue

            if stripped:
                chunk_has_content = True
            out.append(line)

        if in_quarto_notes and quarto_note_buf:
            note_txt = "\n".join(quarto_note_buf).strip()
            if note_txt:
                out.append(f"<!-- notes: {note_txt} -->")

        return "\n".join(out)

    @staticmethod
    def _table_data_to_markdown(table_data: Optional[List[List[str]]]) -> str:
        """Re-serializes parsed ``SlideItem.table_data`` into a GFM pipe table."""
        if not table_data:
            return ""
        ncols = max((len(r) for r in table_data), default=0)
        if ncols <= 0:
            return ""
        norm_rows = [
            [str(r[c] if c < len(r) else "").replace("|", r"\|") for c in range(ncols)]
            for r in table_data
        ]
        lines = [
            "| " + " | ".join(norm_rows[0]) + " |",
            "| " + " | ".join(["---"] * ncols) + " |",
        ]
        for row in norm_rows[1:]:
            lines.append("| " + " | ".join(row) + " |")
        return "\n".join(lines)

    @classmethod
    def _parse_slides_fallback(
        cls,
        body: str,
        deck_meta: Dict[str, str],
        meta: Dict[str, str],
        title: str,
    ) -> Tuple[Dict[str, str], List[Slide]]:
        """Self-contained fallback parser used only if ``PptxExporter`` cannot be imported."""
        slides_raw: List[Tuple[str, List[str]]] = []
        current_title: Optional[str] = None
        current_lines: List[str] = []
        in_code = False
        code_fence = ""

        def _flush() -> None:
            nonlocal current_title, current_lines
            joined = "\n".join(current_lines).strip()
            if current_title is not None or joined:
                slides_raw.append((current_title or f"Slide {len(slides_raw) + 1}", list(current_lines)))
            current_title = None
            current_lines = []

        for line in body.splitlines():
            stripped = line.strip()
            m_fence = re.match(r"^(`{3,}|~{3,})", stripped)
            if m_fence:
                if not in_code:
                    in_code = True
                    code_fence = m_fence.group(1)
                elif stripped.startswith(code_fence[0] * len(code_fence)):
                    in_code = False
                    code_fence = ""
                current_lines.append(line)
                continue

            if not in_code:
                if re.fullmatch(r"-{3,}", stripped):
                    _flush()
                    continue
                m_h2 = re.match(r"^##\s+(.+)$", stripped)
                if m_h2:
                    _flush()
                    current_title = m_h2.group(1).strip()
                    continue
                m_sec = re.match(r"^\\(?:sub)?section\*?\{([^}]+)\}", stripped)
                if m_sec:
                    _flush()
                    current_title = m_sec.group(1).strip()
                    continue
                m_h1 = re.match(r"^#\s+(.+)$", stripped)
                if m_h1:
                    if not slides_raw and current_title is None and not "".join(current_lines).strip():
                        if title == "Presentation" and not meta.get("title"):
                            deck_meta["title"] = m_h1.group(1).strip()
                        else:
                            current_title = m_h1.group(1).strip()
                    else:
                        _flush()
                        current_title = m_h1.group(1).strip()
                    continue

            current_lines.append(line)

        _flush()

        slides: List[Slide] = []
        for idx, (s_title, s_lines) in enumerate(slides_raw):
            clean_body, notes = _extract_presenter_notes("\n".join(s_lines))
            slides.append(Slide(title=s_title, body=clean_body, notes=notes, index=idx))

        if not slides:
            slides.append(Slide(title=deck_meta["title"], body="", notes="", index=0))

        return deck_meta, slides

    @classmethod
    def parse_slides(
        cls,
        content: str,
        title: str = "Presentation",
        author: str = "",
    ) -> Tuple[Dict[str, str], List[Slide]]:
        meta, body = _strip_yaml_frontmatter(content)
        deck_meta = {
            "title": meta.get("title") or title,
            "author": meta.get("author") or author,
            "subtitle": meta.get("subtitle", ""),
            "date": meta.get("date", ""),
        }

        # Extract LaTeX \title / \author / \begin{document}...\end{document} if present
        m_doc = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", body, flags=re.DOTALL)
        if m_doc:
            m_t = re.search(r"\\title\{([^}]+)\}", body)
            m_a = re.search(r"\\author\{([^}]+)\}", body)
            if m_t and not meta.get("title"):
                deck_meta["title"] = m_t.group(1).strip()
            if m_a and not meta.get("author"):
                deck_meta["author"] = m_a.group(1).strip()
            body = re.sub(r"\\maketitle\s*", "", m_doc.group(1))

        # Delegate cleanly to PptxExporter.markdown_to_slides() so Beamer, Reveal.js, and PPTX
        # share one unified slide-break and speaker-notes parser (with safe fallback on ImportError).
        try:
            from .pptx_export import PptxExporter

            normalized_body = cls._normalize_body_for_unified_parser(body)
            slide_items = PptxExporter.markdown_to_slides(normalized_body)

            # Absorb a bare title-only '# Deck Title' stub into deck_meta when Beamer/Reveal
            # already emit their own title slide from deck_meta.
            if (
                len(slide_items) > 1
                and slide_items[0].layout == "title"
                and not slide_items[0].body_markdown.strip()
                and not slide_items[0].speaker_notes.strip()
                and not slide_items[0].image_path
                and not slide_items[0].table_data
                and not slide_items[0].subtitle.strip()
                and title == "Presentation"
                and not meta.get("title")
            ):
                deck_meta["title"] = slide_items[0].title or deck_meta["title"]
                slide_items = slide_items[1:]

            slides: List[Slide] = []
            for idx, item in enumerate(slide_items):
                body_parts: List[str] = []
                if item.subtitle.strip():
                    body_parts.append(f"### {item.subtitle.strip()}")
                if item.body_markdown.strip():
                    body_parts.append(item.body_markdown.strip())
                if item.image_path and item.image_path not in item.body_markdown:
                    body_parts.append(f"![]({item.image_path})")
                if item.table_data:
                    tbl_md = cls._table_data_to_markdown(item.table_data)
                    if tbl_md:
                        body_parts.append(tbl_md)
                slides.append(
                    Slide(
                        title=item.title or f"Slide {idx + 1}",
                        body="\n\n".join(body_parts),
                        notes=item.speaker_notes.strip(),
                        index=idx,
                    )
                )

            if not slides:
                slides.append(Slide(title=deck_meta["title"], body="", notes="", index=0))
            return deck_meta, slides
        except ImportError as exc:
            log_suppressed(_logger, "PptxExporter unavailable; falling back to local slide parser", exc)
            return cls._parse_slides_fallback(body, deck_meta, meta, title)

    @classmethod
    def _body_to_beamer(cls, body: str) -> Tuple[str, bool]:
        """Converts slide body Markdown to Beamer LaTeX. Returns (tex, needs_fragile)."""
        lines = body.splitlines()
        out: List[str] = []
        needs_fragile = False
        in_code = False
        code_fence = ""
        code_env = "verbatim"
        in_itemize = False
        in_enum = False
        i = 0
        n = len(lines)

        def _close_lists() -> None:
            nonlocal in_itemize, in_enum
            if in_itemize:
                out.append("  \\end{itemize}")
                in_itemize = False
            if in_enum:
                out.append("  \\end{enumerate}")
                in_enum = False

        while i < n:
            line = lines[i]
            s = line.strip()

            m_cf = re.match(r"^(`{3,})(.*)$", s)
            if m_cf:
                fence_tok = m_cf.group(1)
                fence_rest = m_cf.group(2).strip()
                if not in_code:
                    _close_lists()
                    # Beamer mandates \begin{frame}[fragile] whenever verbatim or lstlisting environments appear
                    needs_fragile = True
                    code_fence = fence_tok
                    if fence_rest:
                        opts = latex_listings_options(fence_rest)
                        out.append(f"  \\begin{{lstlisting}}[{opts}]" if opts else "  \\begin{lstlisting}")
                        code_env = "lstlisting"
                    else:
                        out.append("  \\begin{verbatim}")
                        code_env = "verbatim"
                    in_code = True
                    i += 1
                    continue
                elif not fence_rest and len(fence_tok) >= len(code_fence):
                    out.append(f"  \\end{{{code_env}}}")
                    in_code = False
                    code_fence = ""
                    code_env = "verbatim"
                    i += 1
                    continue

            if in_code:
                # Neutralize premature \end{lstlisting} / \end{verbatim} breakout inside code blocks
                safe_line = re.sub(
                    r"\\end\s*\{\s*(lstlisting|verbatim|frame)\s*\}",
                    r"\\end {\1}",
                    line,
                    flags=re.IGNORECASE,
                )
                out.append(safe_line)
                i += 1
                continue

            # Markdown pipe table
            if s.startswith("|") and s.endswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
                _close_lists()
                headers = [c.strip() for c in s.strip("|").split("|")]
                i += 2
                rows: List[List[str]] = []
                while i < n and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                    rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                    i += 1
                col_spec = "l" * max(1, len(headers))
                out.append("  \\begin{center}")
                out.append(f"  \\begin{{tabular}}{{{col_spec}}}")
                out.append("    \\toprule")
                out.append("    " + " & ".join(f"\\textbf{{{_latex_escape_inline(h)}}}" for h in headers) + " \\\\")
                out.append("    \\midrule")
                for row in rows:
                    padded = row + [""] * (len(headers) - len(row))
                    out.append("    " + " & ".join(_latex_escape_inline(c) for c in padded[: len(headers)]) + " \\\\")
                out.append("    \\bottomrule")
                out.append("  \\end{tabular}")
                out.append("  \\end{center}")
                continue

            # Image (sanitize path strictly to block LaTeX injection via \includegraphics{...})
            m_img = re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", s)
            if m_img:
                _close_lists()
                cap = _latex_escape_inline(m_img.group(1).strip())
                raw_path = m_img.group(2).strip()
                if re.search(r"[\r\n\x00-\x1f\\{}%$#&~^]", raw_path) or ".." in raw_path.replace("\\", "/").split("/"):
                    out.append(f"  {_latex_escape_inline(m_img.group(1).strip() or raw_path)}")
                else:
                    out.append("  \\begin{center}")
                    out.append(f"    \\includegraphics[width=0.75\\linewidth,height=0.58\\textheight,keepaspectratio]{{{raw_path}}}")
                    if cap:
                        out.append(f"    \\\\\\small {cap}")
                    out.append("  \\end{center}")
                i += 1
                continue

            # Bullets
            if s.startswith("- ") or s.startswith("* "):
                if in_enum:
                    out.append("  \\end{enumerate}")
                    in_enum = False
                if not in_itemize:
                    out.append("  \\begin{itemize}")
                    in_itemize = True
                out.append(f"    \\item {_latex_escape_inline(s[2:].strip())}")
                i += 1
                continue

            # Numbered list
            m_num = re.match(r"^\d+\.\s+(.+)$", s)
            if m_num:
                if in_itemize:
                    out.append("  \\end{itemize}")
                    in_itemize = False
                if not in_enum:
                    out.append("  \\begin{enumerate}")
                    in_enum = True
                out.append(f"    \\item {_latex_escape_inline(m_num.group(1).strip())}")
                i += 1
                continue

            if not s:
                _close_lists()
                out.append("")
                i += 1
                continue

            _close_lists()
            if s.startswith("### "):
                out.append(f"  \\textbf{{{_latex_escape_inline(s[4:].strip())}}}\\\\")
            elif s.startswith("> "):
                out.append(f"  \\begin{{quote}}{_latex_escape_inline(s[2:].strip())}\\end{{quote}}")
            else:
                out.append(f"  {_latex_escape_inline(s)}")
            i += 1

        _close_lists()
        if in_code:
            out.append(f"  \\end{{{code_env}}}")
        return "\n".join(out), needs_fragile

    @classmethod
    def export_beamer(
        cls,
        content: str,
        output_path: Optional[str] = None,
        *,
        title: str = "Presentation",
        author: str = "Author",
        subtitle: str = "",
        theme: str = "Madrid",
        aspect_ratio: str = "169",
        include_notes: bool = False,
    ) -> str:
        """Exports manuscript slides as a clean, compilable LaTeX Beamer ``.tex`` deck."""
        clean_theme = str(theme or "Madrid").strip()
        if not _SAFE_BEAMER_THEME_RE.fullmatch(clean_theme):
            raise ValueError(f"Invalid Beamer theme name: {theme!r}")
        clean_aspect = str(aspect_ratio or "169").strip()
        if not _SAFE_ASPECT_RATIO_RE.fullmatch(clean_aspect):
            raise ValueError(f"Invalid Beamer aspect_ratio: {aspect_ratio!r}")

        meta, slides = cls.parse_slides(content, title=title, author=author)
        deck_title = _latex_escape_inline(meta["title"])
        deck_author = _latex_escape_inline(meta["author"] or author)
        deck_subtitle = _latex_escape_inline(subtitle or meta.get("subtitle", ""))

        # Pre-render slide bodies so listings/xcolor preamble packages are emitted only if lstlisting is used
        rendered_slides = [cls._body_to_beamer(slide.body) for slide in slides]
        uses_listings = any(r"\begin{lstlisting}" in bt for bt, _ in rendered_slides)

        tex_lines = [
            f"\\documentclass[aspectratio={clean_aspect}]{{beamer}}",
            f"\\usetheme{{{clean_theme}}}",
            "\\usepackage[utf8]{inputenc}",
            "\\usepackage{amsmath,amssymb}",
            "\\usepackage{graphicx}",
            "\\usepackage{booktabs}",
            "\\usepackage{hyperref}",
        ]
        if uses_listings:
            tex_lines.append("\\usepackage{listings}")
            tex_lines.append("\\usepackage{xcolor}")
            tex_lines.append(build_latex_lstset_preamble())
        if include_notes:
            tex_lines.append("\\setbeameroption{show notes}")
        tex_lines.extend(
            [
                f"\\title{{{deck_title}}}",
                f"\\author{{{deck_author}}}",
                "\\date{\\today}",
            ]
        )
        if deck_subtitle:
            tex_lines.append(f"\\subtitle{{{deck_subtitle}}}")
        tex_lines.extend(
            [
                "",
                "\\begin{document}",
                "",
                "\\begin{frame}",
                "  \\titlepage",
                "\\end{frame}",
                "",
            ]
        )

        for slide, (body_tex, needs_fragile) in zip(slides, rendered_slides):
            opt = "[fragile]" if needs_fragile else ""
            safe_title = _latex_escape_inline(slide.title)
            tex_lines.append(f"\\begin{{frame}}{opt}{{{safe_title}}}")
            if body_tex.strip():
                tex_lines.append(body_tex)
            if slide.notes:
                tex_lines.append(f"  \\note{{{_latex_escape_inline(slide.notes)}}}")
            tex_lines.append("\\end{frame}")
            tex_lines.append("")

        tex_lines.append("\\end{document}\n")
        tex = "\n".join(tex_lines)
        if output_path:
            atomic_write(output_path, tex)
        return tex

    @staticmethod
    def _sanitize_html_url(raw_url: str, *, allow_data_image: bool = False) -> Optional[str]:
        """
        Validate a Markdown link/image URL for offline Reveal.js HTML5 export.
        Blocks `javascript:`, `vbscript:`, `data:text/html`, `data:image/svg+xml`,
        and any unrecognized executable URI scheme (including control-char/entity obfuscations).
        """
        unescaped = html.unescape(raw_url or "").strip()
        if not unescaped:
            return None
        # Strip ASCII control chars & whitespace when inspecting scheme so `java\tscript:` cannot bypass
        compact = re.sub(r"[\x00-\x20]+", "", unescaped).lower()
        if compact.startswith(("javascript:", "vbscript:")):
            return None
        if compact.startswith("data:"):
            if allow_data_image and re.match(r"^data:image/(?:png|jpeg|jpg|gif|webp);base64,", compact):
                return html.escape(unescaped, quote=True)
            return None
        # Check for any explicit URI scheme (letters/digits/+/-/. followed by ':')
        m_scheme = re.match(r"^([a-z][a-z0-9+.\-]*):", compact)
        if m_scheme:
            if m_scheme.group(1) not in ("http", "https", "mailto"):
                return None
        return html.escape(unescaped, quote=True)

    @classmethod
    def _inline_md_to_html(cls, text: str, *, dark: bool = True) -> str:
        # Protect inline `code` spans and emitted HTML tags in nonced slots BEFORE bold/italic/citation passes
        nonce = secrets.token_hex(4)
        code_slots: List[str] = []

        def _hold_html(frag: str) -> str:
            idx = len(code_slots)
            code_slots.append(frag)
            return f"@@MWREVCODE{nonce}X{idx}@@"

        def _hold_code(m: re.Match) -> str:
            return _hold_html(format_inline_code_html(m.group(1), dark=dark))

        staged = re.sub(r"`([^`]+)`", _hold_code, str(text or ""))
        s = html.escape(staged)

        # Images (block unsafe schemes such as javascript:, vbscript:, data:image/svg+xml)
        def _img_repl(m: re.Match) -> str:
            alt = m.group(1)
            safe_src = cls._sanitize_html_url(m.group(2), allow_data_image=True)
            if not safe_src:
                return _hold_html(f'<span class="slide-fig-blocked">{alt}</span>')
            return _hold_html(
                f'<figure class="slide-fig"><img src="{safe_src}" alt="{alt}"/><figcaption>{alt}</figcaption></figure>'
            )

        s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _img_repl, s)

        # Links (block javascript:, vbscript:, data: XSS payloads)
        def _link_repl(m: re.Match) -> str:
            label = m.group(1)
            safe_href = cls._sanitize_html_url(m.group(2), allow_data_image=False)
            if not safe_href:
                return _hold_html(f'<span class="blocked-link">{label}</span>')
            return _hold_html(f'<a href="{safe_href}">{label}</a>')

        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link_repl, s)

        # Bold / Italic
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<em>\1</em>", s)
        # Pandoc citations
        s = re.sub(r"\[@([A-Za-z0-9_\-:.;, ]+)\]", r'<span class="cite">[\1]</span>', s)
        for idx, code_html in enumerate(code_slots):
            s = s.replace(f"@@MWREVCODE{nonce}X{idx}@@", code_html)
        return s

    @classmethod
    def _body_to_html(cls, body: str, *, dark: bool = True) -> str:
        lines = body.splitlines()
        out: List[str] = []
        in_code = False
        code_lang = ""
        code_buf: List[str] = []
        in_ul = False
        in_ol = False
        i = 0
        n = len(lines)

        def _close_lists() -> None:
            nonlocal in_ul, in_ol
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if in_ol:
                out.append("</ol>")
                in_ol = False

        while i < n:
            line = lines[i]
            s = line.strip()

            if s.startswith("```"):
                _close_lists()
                if not in_code:
                    in_code = True
                    code_lang = s[3:].strip()
                    code_buf = []
                else:
                    out.append(
                        highlight_to_html(
                            "\n".join(code_buf),
                            code_lang,
                            dark=dark,
                            include_language_badge=bool(code_lang),
                        )
                    )
                    in_code = False
                    code_lang = ""
                    code_buf = []
                i += 1
                continue

            if in_code:
                code_buf.append(line)
                i += 1
                continue

            # Pipe table
            if s.startswith("|") and s.endswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
                _close_lists()
                headers = [c.strip() for c in s.strip("|").split("|")]
                i += 2
                rows: List[List[str]] = []
                while i < n and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                    rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                    i += 1
                thead = "".join(f"<th>{cls._inline_md_to_html(h, dark=dark)}</th>" for h in headers)
                tbody = "".join(
                    "<tr>" + "".join(f"<td>{cls._inline_md_to_html(c, dark=dark)}</td>" for c in r) + "</tr>"
                    for r in rows
                )
                out.append(f'<table class="slide-table"><thead><tr>{thead}</tr></thead><tbody>{tbody}</tbody></table>')
                continue

            if s.startswith("- ") or s.startswith("* "):
                if in_ol:
                    out.append("</ol>")
                    in_ol = False
                if not in_ul:
                    out.append("<ul>")
                    in_ul = True
                out.append(f"<li>{cls._inline_md_to_html(s[2:].strip(), dark=dark)}</li>")
                i += 1
                continue

            m_num = re.match(r"^\d+\.\s+(.+)$", s)
            if m_num:
                if in_ul:
                    out.append("</ul>")
                    in_ul = False
                if not in_ol:
                    out.append("<ol>")
                    in_ol = True
                out.append(f"<li>{cls._inline_md_to_html(m_num.group(1).strip(), dark=dark)}</li>")
                i += 1
                continue

            if not s:
                _close_lists()
                i += 1
                continue

            _close_lists()
            if s.startswith("### "):
                out.append(f"<h3>{cls._inline_md_to_html(s[4:].strip(), dark=dark)}</h3>")
            elif s.startswith("> "):
                out.append(f"<blockquote>{cls._inline_md_to_html(s[2:].strip(), dark=dark)}</blockquote>")
            elif s.startswith("$$") and s.endswith("$$") and len(s) > 4:
                out.append(f'<div class="math-block">{html.escape(s[2:-2].strip())}</div>')
            else:
                out.append(f"<p>{cls._inline_md_to_html(s, dark=dark)}</p>")
            i += 1

        _close_lists()
        if in_code and code_buf:
            out.append(
                highlight_to_html(
                    "\n".join(code_buf),
                    code_lang,
                    dark=dark,
                    include_language_badge=bool(code_lang),
                )
            )
        return "\n".join(out)

    @classmethod
    def export_reveal_html(
        cls,
        content: str,
        output_path: Optional[str] = None,
        *,
        title: str = "Presentation",
        author: str = "Author",
        subtitle: str = "",
        theme: str = "dark",
    ) -> str:
        """
        Exports a 100% self-contained offline Reveal.js-style HTML5 slide deck with:
        - Keyboard arrow / Space / PageUp / PageDown / Home / End navigation
        - Animated progress bar & slide counter
        - Toggleable Presenter Notes drawer ('S' key)
        - Dark and Light themes ('T' key)
        - Zero external CDN links!
        """
        meta, slides = cls.parse_slides(content, title=title, author=author)
        deck_title = meta["title"]
        deck_author = meta["author"] or author
        deck_subtitle = subtitle or meta.get("subtitle", "")
        initial_theme = "light" if str(theme).lower() == "light" else "dark"

        # Title slide + content slides
        slide_sections: List[str] = [
            f"""<section class="slide title-slide active" data-index="0" data-notes="">
              <div class="slide-inner">
                <h1>{html.escape(deck_title)}</h1>
                {f'<p class="subtitle">{html.escape(deck_subtitle)}</p>' if deck_subtitle else ''}
                <p class="author">{html.escape(deck_author)}</p>
              </div>
            </section>"""
        ]

        for idx, slide in enumerate(slides, start=1):
            body_html = cls._body_to_html(slide.body, dark=(initial_theme != "light"))
            notes_attr = html.escape(slide.notes or "", quote=True)
            slide_sections.append(
                f"""<section class="slide" data-index="{idx}" data-notes="{notes_attr}">
                  <div class="slide-inner">
                    <h2>{html.escape(slide.title)}</h2>
                    <div class="slide-body">{body_html}</div>
                  </div>
                </section>"""
            )

        total_slides = len(slide_sections)
        html_doc = f"""<!DOCTYPE html>
<html lang="en" data-theme="{initial_theme}">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>{html.escape(deck_title)}</title>
<style>
  :root[data-theme="dark"] {{
    --bg: #0f172a; --surface: #1e293b; --fg: #f8fafc; --muted: #94a3b8;
    --accent: #38bdf8; --border: #334155; --code-bg: #020617;
  }}
  :root[data-theme="light"] {{
    --bg: #f8fafc; --surface: #ffffff; --fg: #0f172a; --muted: #475569;
    --accent: #0284c7; --border: #cbd5e1; --code-bg: #f1f5f9;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--fg); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; height: 100vh; display: flex; flex-direction: column; overflow: hidden; }}
  .deck {{ flex: 1; position: relative; display: flex; align-items: center; justify-content: center; padding: 36px 56px; }}
  .slide {{ display: none; width: 100%; max-width: 1040px; min-height: 68vh; background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 48px 56px; box-shadow: 0 20px 45px rgba(0,0,0,0.28); overflow-y: auto; max-height: 82vh; }}
  .slide.active {{ display: flex; flex-direction: column; justify-content: center; animation: fadeIn 0.2s ease-out; }}
  @keyframes fadeIn {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: translateY(0); }} }}
  .title-slide {{ text-align: center; }}
  .title-slide h1 {{ font-size: 2.6rem; margin: 0 0 14px 0; color: var(--accent); }}
  .title-slide .subtitle {{ font-size: 1.3rem; color: var(--muted); margin: 0 0 24px 0; }}
  .title-slide .author {{ font-size: 1.1rem; color: var(--fg); opacity: 0.85; }}
  .slide h2 {{ font-size: 1.9rem; margin: 0 0 20px 0; border-bottom: 2px solid var(--accent); padding-bottom: 10px; }}
  .slide-body {{ font-size: 1.18rem; line-height: 1.65; }}
  .slide-body ul, .slide-body ol {{ padding-left: 1.5em; }}
  .slide-body li {{ margin-bottom: 10px; }}
  .slide-body pre {{ background: var(--code-bg); border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; overflow-x: auto; font-size: 0.92rem; }}
  .slide-body code {{ background: var(--code-bg); padding: 2px 5px; border-radius: 4px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
  .slide-body pre code {{ background: transparent; padding: 0; }}
  .slide-body blockquote {{ border-left: 4px solid var(--accent); margin: 12px 0; padding: 8px 16px; color: var(--muted); }}
  .slide-table {{ width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 0.98rem; }}
  .slide-table th, .slide-table td {{ border: 1px solid var(--border); padding: 8px 12px; text-align: left; }}
  .slide-table th {{ background: var(--code-bg); }}
  .slide-fig {{ text-align: center; margin: 14px 0; }}
  .slide-fig img {{ max-width: 100%; max-height: 46vh; border-radius: 8px; }}
  .slide-fig figcaption {{ font-size: 0.9rem; color: var(--muted); margin-top: 6px; }}
  .math-block {{ text-align: center; font-family: Georgia, serif; font-style: italic; padding: 10px; background: var(--code-bg); border-radius: 8px; margin: 12px 0; }}
  .cite {{ color: var(--accent); font-size: 0.9em; }}
  .notes-drawer {{ display: none; background: var(--surface); border-top: 2px solid var(--accent); padding: 12px 24px; max-height: 22vh; overflow-y: auto; }}
  .notes-drawer.open {{ display: block; }}
  .notes-drawer h4 {{ margin: 0 0 6px 0; font-size: 12px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--accent); }}
  .notes-drawer p {{ margin: 0; font-size: 14px; color: var(--muted); white-space: pre-wrap; }}
  .controls-bar {{ display: flex; align-items: center; justify-content: space-between; padding: 8px 20px; background: var(--surface); border-top: 1px solid var(--border); font-size: 13px; }}
  .controls-bar button {{ background: var(--bg); color: var(--fg); border: 1px solid var(--border); border-radius: 6px; padding: 5px 12px; cursor: pointer; font-size: 12px; }}
  .controls-bar button:hover {{ border-color: var(--accent); }}
  .progress-track {{ height: 4px; width: 100%; background: var(--border); }}
  .progress-fill {{ height: 100%; width: {100.0 / max(1, total_slides):.2f}%; background: var(--accent); transition: width 0.2s ease; }}
</style>
</head>
<body>
  <div class="progress-track"><div id="progress-fill" class="progress-fill"></div></div>
  <main class="deck" id="deck">
    {"".join(slide_sections)}
  </main>
  <aside id="notes-drawer" class="notes-drawer">
    <h4>Presenter Notes</h4>
    <p id="notes-text">No speaker notes for this slide.</p>
  </aside>
  <footer class="controls-bar">
    <div>
      <button id="btn-prev" title="Previous Slide (Left Arrow)">Prev</button>
      <button id="btn-next" title="Next Slide (Right Arrow / Space)">Next</button>
      <span id="slide-counter" style="margin-left:10px;color:var(--muted);">1 / {total_slides}</span>
    </div>
    <div>
      <button id="btn-notes" title="Toggle Presenter Notes (S)">Notes (S)</button>
      <button id="btn-theme" title="Toggle Dark/Light Theme (T)">Theme (T)</button>
    </div>
  </footer>
<script>
(function() {{
  const slides = Array.from(document.querySelectorAll(".slide"));
  const counter = document.getElementById("slide-counter");
  const fill = document.getElementById("progress-fill");
  const notesDrawer = document.getElementById("notes-drawer");
  const notesText = document.getElementById("notes-text");
  let idx = 0;

  function show(n) {{
    idx = Math.max(0, Math.min(slides.length - 1, n));
    slides.forEach((s, i) => s.classList.toggle("active", i === idx));
    counter.textContent = (idx + 1) + " / " + slides.length;
    fill.style.width = (((idx + 1) / Math.max(1, slides.length)) * 100).toFixed(2) + "%";
    const note = slides[idx].getAttribute("data-notes") || "";
    notesText.textContent = note.trim() ? note : "No speaker notes for this slide.";
  }}

  function toggleTheme() {{
    const root = document.documentElement;
    root.setAttribute("data-theme", root.getAttribute("data-theme") === "dark" ? "light" : "dark");
  }}

  document.getElementById("btn-prev").onclick = () => show(idx - 1);
  document.getElementById("btn-next").onclick = () => show(idx + 1);
  document.getElementById("btn-notes").onclick = () => notesDrawer.classList.toggle("open");
  document.getElementById("btn-theme").onclick = toggleTheme;

  document.addEventListener("keydown", ev => {{
    if (ev.key === "ArrowRight" || ev.key === " " || ev.key === "PageDown") {{ ev.preventDefault(); show(idx + 1); }}
    else if (ev.key === "ArrowLeft" || ev.key === "PageUp") {{ ev.preventDefault(); show(idx - 1); }}
    else if (ev.key === "Home") {{ ev.preventDefault(); show(0); }}
    else if (ev.key === "End") {{ ev.preventDefault(); show(slides.length - 1); }}
    else if (ev.key === "s" || ev.key === "S") {{ notesDrawer.classList.toggle("open"); }}
    else if (ev.key === "t" || ev.key === "T") {{ toggleTheme(); }}
  }});
  show(0);
}})();
</script>
</body>
</html>
"""
        if output_path:
            atomic_write(output_path, html_doc)
        return html_doc


# ==============================================================================
# 3. Typst Exporter (.typ markup + optional local `typst compile`)
# ==============================================================================

_LATEX_TO_TYPST_SYMBOLS = (
    (r"\\sum\b", "sum"),
    (r"\\prod\b", "product"),
    (r"\\int\b", "integral"),
    (r"\\infty\b", "infinity"),
    (r"\\cdot\b", "dot"),
    (r"\\times\b", "times"),
    (r"\\pm\b", "plus.minus"),
    (r"\\leq?\b", "<="),
    (r"\\geq?\b", ">="),
    (r"\\neq?\b", "!="),
    (r"\\approx\b", "approx"),
    (r"\\to\b", "->"),
    (r"\\rightarrow\b", "->"),
    (r"\\leftarrow\b", "<-"),
    (r"\\alpha\b", "alpha"),
    (r"\\beta\b", "beta"),
    (r"\\gamma\b", "gamma"),
    (r"\\delta\b", "delta"),
    (r"\\epsilon\b", "epsilon"),
    (r"\\lambda\b", "lambda"),
    (r"\\mu\b", "mu"),
    (r"\\sigma\b", "sigma"),
    (r"\\pi\b", "pi"),
    (r"\\theta\b", "theta"),
)


def _extract_balanced_brace(text: str, pos: int) -> Optional[Tuple[str, int]]:
    """Extracts a balanced `{...}` group starting at `pos` (skipping leading whitespace)."""
    n = len(text)
    while pos < n and text[pos] in " \t":
        pos += 1
    if pos >= n or text[pos] != "{":
        return None
    depth = 1
    i = pos + 1
    while i < n and depth > 0:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    if depth != 0:
        return None
    return text[pos + 1:i - 1], i


def _convert_latex_math_to_typst(expr: str) -> str:
    """
    Recursively converts LaTeX math into valid Typst math syntax using balanced-brace
    parsing so nested expressions like `\\frac{1}{\\sqrt{2}}` and braced scripts like
    `x^{2}` / `x_{i+1}` emit valid Typst `(1) / (sqrt(2))` and `x^(2)` / `x_(i+1)`.
    """
    src = (expr or "").strip()
    if not src:
        return ""

    out: List[str] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        # Escaped literal braces \{ and \} stay literal in Typst math
        if ch == "\\" and i + 1 < n and src[i + 1] in "{}":
            out.append(src[i:i + 2])
            i += 2
            continue

        # Balanced-brace macros: \frac, \dfrac, \tfrac, \sqrt, \text, \mathrm, \mathbf
        if ch == "\\":
            m_cmd = re.match(r"\\([A-Za-z]+)", src[i:])
            if m_cmd:
                cmd = m_cmd.group(1)
                after = i + m_cmd.end()
                if cmd in ("frac", "dfrac", "tfrac"):
                    num_res = _extract_balanced_brace(src, after)
                    if num_res is not None:
                        den_res = _extract_balanced_brace(src, num_res[1])
                        if den_res is not None:
                            num_typ = _convert_latex_math_to_typst(num_res[0])
                            den_typ = _convert_latex_math_to_typst(den_res[0])
                            out.append(f"({num_typ}) / ({den_typ})")
                            i = den_res[1]
                            continue
                elif cmd == "sqrt":
                    pos = after
                    while pos < n and src[pos] in " \t":
                        pos += 1
                    root_deg = None
                    if pos < n and src[pos] == "[":
                        end_br = src.find("]", pos + 1)
                        if end_br > pos:
                            root_deg = _convert_latex_math_to_typst(src[pos + 1:end_br])
                            pos = end_br + 1
                    arg_res = _extract_balanced_brace(src, pos)
                    if arg_res is not None:
                        inner_typ = _convert_latex_math_to_typst(arg_res[0])
                        if root_deg:
                            out.append(f"root({root_deg}, {inner_typ})")
                        else:
                            out.append(f"sqrt({inner_typ})")
                        i = arg_res[1]
                        continue
                elif cmd in ("text", "mathrm"):
                    arg_res = _extract_balanced_brace(src, after)
                    if arg_res is not None:
                        out.append(f'"{_escape_typst_string(arg_res[0])}"')
                        i = arg_res[1]
                        continue
                elif cmd in ("mathbf", "boldsymbol"):
                    arg_res = _extract_balanced_brace(src, after)
                    if arg_res is not None:
                        out.append(f"bold({_convert_latex_math_to_typst(arg_res[0])})")
                        i = arg_res[1]
                        continue

        # Braced superscript / subscript: x^{2} -> x^(2), x_{i+1} -> x_(i+1)
        if ch in ("^", "_"):
            arg_res = _extract_balanced_brace(src, i + 1)
            if arg_res is not None:
                inner_typ = _convert_latex_math_to_typst(arg_res[0])
                out.append(f"{ch}({inner_typ})")
                i = arg_res[1]
                continue

        # Any remaining standalone LaTeX grouping `{...}` -> `(...)` (Typst rejects bare braces in math)
        if ch == "{":
            arg_res = _extract_balanced_brace(src, i)
            if arg_res is not None:
                out.append(f"({_convert_latex_math_to_typst(arg_res[0])})")
                i = arg_res[1]
                continue

        out.append(ch)
        i += 1

    res_str = "".join(out)
    for pat, rep in _LATEX_TO_TYPST_SYMBOLS:
        res_str = re.sub(pat, rep, res_str)
    return res_str


def _escape_typst_string(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")


def _escape_typst_prose_at(s: str) -> str:
    """Escapes Typst markup/code injection characters (`\\`, `#`, `@`, `[`, `]`, `<`, `>`, `$`, `//`, `/*`) in prose."""
    raw = str(s or "")
    out: List[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch in ("\\", "#", "@", "[", "]", "<", ">", "$"):
            out.append("\\" + ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] in ("/", "*"):
            out.append("\\/" + raw[i + 1])
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class TypstExporter:
    """
    Converts Markdown or Multi-Writer project manuscripts into clean Typst ``.typ`` markup
    (``= Heading``, ``#figure``, ``table(...)``, ``$math$``, ``@citekey``) and compiles with
    local ``typst compile`` when available.
    """

    @classmethod
    def _convert_inline_with_meta(cls, text: str) -> Tuple[str, bool]:
        """
        Converts inline Markdown/LaTeX to Typst content and reports whether at least
        one genuine Pandoc or LaTeX citation was emitted.
        """
        nonce = secrets.token_hex(4)
        slots: List[str] = []
        found_citation = False

        def _hold(val: str) -> str:
            idx = len(slots)
            slots.append(val)
            return f"\x00MWTYP{nonce}_{idx}\x00"

        s = re.sub(r"`([^`]+)`", lambda m: _hold(f"`{m.group(1)}`"), str(text or ""))
        s = re.sub(
            r"\$\$(.+?)\$\$",
            lambda m: _hold(f"$ {_convert_latex_math_to_typst(m.group(1))} $"),
            s,
            flags=re.DOTALL,
        )
        s = re.sub(
            r"(?<!\\)\$([^$\n]+?)(?<!\\)\$",
            lambda m: _hold(f"${_convert_latex_math_to_typst(m.group(1))}$"),
            s,
        )

        # Citations: [@key1; @key2] and LaTeX \cite{key} / \parencite{key} / \textcite{key}
        def _pandoc_cite(m: re.Match) -> str:
            nonlocal found_citation
            keys = re.findall(r"(?<![A-Za-z0-9_.])@([A-Za-z0-9_][A-Za-z0-9_:\-.]*)", m.group(1))
            if keys:
                found_citation = True
                return _hold(" ".join(f"@{k}" for k in keys))
            return m.group(0)

        s = re.sub(r"\[([^\[\]]*(?<![A-Za-z0-9_.])@[A-Za-z0-9_][^\[\]]*)\]", _pandoc_cite, s)

        def _latex_cite(m: re.Match) -> str:
            nonlocal found_citation
            keys = [re.sub(r"[^A-Za-z0-9_:\-.]", "", k.strip()) for k in m.group(1).split(",")]
            keys = [k for k in keys if k]
            if keys:
                found_citation = True
            return _hold(" ".join(f"@{k}" for k in keys))

        s = re.sub(r"\\(?:paren|text|auto)?cite[pt]?\*?(?:\[[^\]]*\]){0,2}\{([^}]+)\}", _latex_cite, s)

        # Images inline
        s = re.sub(
            r"!\[([^\]]*)\]\(([^)]+)\)",
            lambda m: _hold(
                f'#figure(image("{_escape_typst_string(m.group(2).strip())}", width: 80%), '
                f'caption: [{_escape_typst_prose_at(m.group(1).strip() or "Figure")}])'
            ),
            s,
        )
        # Links (escape prose markup inside content label, never inside string URL literal)
        s = re.sub(
            r"\[([^\]]+)\]\(([^)]+)\)",
            lambda m: _hold(
                f'#link("{_escape_typst_string(m.group(2).strip())}")[{_escape_typst_prose_at(m.group(1))}]'
            ),
            s,
        )

        # Bold **x** -> *x*, Italic *x* -> _x_ (escape any Typst prose directives inside spans)
        s = re.sub(r"\*\*(.+?)\*\*", lambda m: _hold(f"*{_escape_typst_prose_at(m.group(1))}*"), s)
        s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", lambda m: _hold(f"_{_escape_typst_prose_at(m.group(1))}_"), s)

        # Escape all remaining raw prose Typst directives (#read, #eval, @, [, ], <, >, //, /*, \)
        s = _escape_typst_prose_at(s)

        for idx, val in enumerate(slots):
            s = s.replace(f"\x00MWTYP{nonce}_{idx}\x00", val)
        return s, found_citation

    @classmethod
    def _convert_inline(cls, text: str) -> str:
        conv, _has_cite = cls._convert_inline_with_meta(text)
        return conv

    @classmethod
    def convert_markdown_to_typst(
        cls,
        content: str,
        *,
        title: str = "Manuscript",
        author: str = "Author",
        bibliography: Optional[str] = None,
    ) -> str:
        """Converts Markdown manuscript text into clean Typst ``.typ`` source."""
        meta, body = _strip_yaml_frontmatter(content)
        doc_title = meta.get("title") or title
        doc_author = meta.get("author") or author

        typ_lines: List[str] = [
            f'#set document(title: "{_escape_typst_string(doc_title)}", author: "{_escape_typst_string(doc_author)}")',
            '#set page(paper: "a4", margin: 2.5cm, numbering: "1")',
            '#set text(size: 11pt)',
            '#set heading(numbering: "1.1")',
            "",
            "#align(center)[",
            f"  #text(size: 18pt, weight: \"bold\")[{_escape_typst_prose_at(doc_title)}] \\",
            f"  #v(0.4em) #text(size: 11pt)[{_escape_typst_prose_at(doc_author)}]",
            "]",
            "#v(1em)",
            "",
        ]

        lines = body.splitlines()
        i = 0
        n = len(lines)
        in_code = False
        has_citations = False

        while i < n:
            line = lines[i]
            s = line.strip()

            if s.startswith("```"):
                if not in_code:
                    # Normalize Quarto {python} / {r} fence tags to Typst code fence language
                    m_qlang = re.match(r"^```\{\s*([a-zA-Z0-9_+\-]+).*\}$", s)
                    if m_qlang:
                        typ_lines.append(f"```{m_qlang.group(1).lower()}")
                    else:
                        typ_lines.append(s)
                    in_code = True
                else:
                    typ_lines.append("```")
                    in_code = False
                i += 1
                continue

            if in_code:
                typ_lines.append(line)
                i += 1
                continue

            # Display math block $$ ... $$
            if s.startswith("$$"):
                if s.endswith("$$") and len(s) > 4:
                    inner = _convert_latex_math_to_typst(s[2:-2])
                    typ_lines.append(f"$ {inner} $")
                    i += 1
                    continue
                math_buf = [s[2:]]
                i += 1
                while i < n and not lines[i].strip().endswith("$$"):
                    math_buf.append(lines[i])
                    i += 1
                if i < n:
                    math_buf.append(lines[i].strip()[:-2])
                    i += 1
                inner = _convert_latex_math_to_typst("\n".join(math_buf))
                typ_lines.append(f"$ {inner} $")
                continue

            # Markdown pipe table -> valid Typst code mode: #figure(table(...)) (NO '#table' inside #figure!)
            if s.startswith("|") and s.endswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
                headers = [c.strip() for c in s.strip("|").split("|")]
                i += 2
                rows: List[List[str]] = []
                while i < n and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                    rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                    i += 1
                ncols = max(1, len(headers))
                typ_lines.append("#figure(")
                typ_lines.append("  table(")
                typ_lines.append(f"    columns: {ncols},")
                hdr_parts: List[str] = []
                for h in headers:
                    hc, h_cite = cls._convert_inline_with_meta(h)
                    if h_cite:
                        has_citations = True
                    hdr_parts.append(f"[*{hc}*]")
                typ_lines.append(f"    table.header({', '.join(hdr_parts)}),")
                for row in rows:
                    padded = row + [""] * (ncols - len(row))
                    cell_parts: List[str] = []
                    for c in padded[:ncols]:
                        cc, c_cite = cls._convert_inline_with_meta(c)
                        if c_cite:
                            has_citations = True
                        cell_parts.append(f"[{cc}]")
                    typ_lines.append(f"    {', '.join(cell_parts)},")
                typ_lines.append("  ),")
                typ_lines.append("  caption: [Table],")
                typ_lines.append(")")
                continue

            # Standalone figure ![Caption](path)
            m_img = re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", s)
            if m_img:
                cap = m_img.group(1).strip() or "Figure"
                path = _escape_typst_string(m_img.group(2).strip())
                cap_typ, cap_cite = cls._convert_inline_with_meta(cap)
                if cap_cite:
                    has_citations = True
                typ_lines.append(f'#figure(\n  image("{path}", width: 80%),\n  caption: [{cap_typ}],\n)')
                i += 1
                continue

            # Headings #..#### -> =..====
            m_hdr = re.match(r"^(#{1,6})\s+(.+)$", s)
            if m_hdr:
                level = "=" * len(m_hdr.group(1))
                hdr_typ, hdr_cite = cls._convert_inline_with_meta(m_hdr.group(2).strip())
                if hdr_cite:
                    has_citations = True
                typ_lines.append(f"{level} {hdr_typ}")
                i += 1
                continue

            # Blockquote
            if s.startswith("> "):
                q_typ, q_cite = cls._convert_inline_with_meta(s[2:].strip())
                if q_cite:
                    has_citations = True
                typ_lines.append(f"#quote[{q_typ}]")
                i += 1
                continue

            # Ordered list -> Typst '+'
            m_ol = re.match(r"^\d+\.\s+(.+)$", s)
            if m_ol:
                conv, ol_cite = cls._convert_inline_with_meta(m_ol.group(1).strip())
                if ol_cite:
                    has_citations = True
                typ_lines.append(f"+ {conv}")
                i += 1
                continue

            # Unordered list
            if s.startswith("- ") or s.startswith("* "):
                conv, ul_cite = cls._convert_inline_with_meta(s[2:].strip())
                if ul_cite:
                    has_citations = True
                typ_lines.append(f"- {conv}")
                i += 1
                continue

            if not s:
                typ_lines.append("")
                i += 1
                continue

            conv, p_cite = cls._convert_inline_with_meta(s)
            if p_cite:
                has_citations = True
            typ_lines.append(conv)
            i += 1

        if in_code:
            typ_lines.append("```")

        if bibliography or has_citations:
            bib_file = _escape_typst_string(bibliography or "references.bib")
            typ_lines.extend(["", f'#bibliography("{bib_file}")'])

        return "\n".join(typ_lines) + "\n"

    @classmethod
    def find_typst_binary(cls) -> Optional[str]:
        """Locate Typst CLI from rootless bundled `tex_bundle/` (`MULTIWRITER_TEX_BUNDLE`) or PATH."""
        try:
            from .dual_engine import discover_tex_engines

            discovered = discover_tex_engines()
            bundled_or_path = discovered.get("typst")
            if bundled_or_path and os.path.isfile(str(bundled_or_path)):
                return str(bundled_or_path)
        except Exception as exc:
            log_suppressed(_logger, "Typst bundled engine discovery failed; falling back to PATH", exc)
        return shutil.which("typst")

    @classmethod
    def compile_typst(
        cls,
        typ_path: str,
        pdf_path: Optional[str] = None,
        timeout: int = 30,
    ) -> Dict[str, Any]:
        """Invokes bundled or PATH ``typst compile`` for sub-second offline PDF typesetting."""
        typst_bin = cls.find_typst_binary()
        if not typst_bin:
            return {
                "compiled": False,
                "typ_path": typ_path,
                "pdf_path": None,
                "message": (
                    "Typst CLI binary not found in the bundled tex_bundle/ directory or on PATH. "
                    "Install Typst (https://typst.app) and ensure `typst` is available on PATH, "
                    "or set MULTIWRITER_TEX_BUNDLE to a directory containing the `typst` executable."
                ),
            }
        abs_typ = os.path.abspath(typ_path)
        root_dir = os.path.dirname(abs_typ) or "."
        target_pdf = os.path.abspath(pdf_path or (os.path.splitext(abs_typ)[0] + ".pdf"))
        target_dir = os.path.dirname(target_pdf)
        if target_dir:
            os.makedirs(target_dir, exist_ok=True)
        fd, tmp_pdf = tempfile.mkstemp(prefix=".mw_typst_", suffix=".pdf", dir=target_dir or None)
        os.close(fd)
        try:
            proc = subprocess.run(
                [typst_bin, "compile", "--root", root_dir, "--", abs_typ, tmp_pdf],
                capture_output=True,
                text=True,
                timeout=max(1, int(timeout)),
            )
            ok = proc.returncode == 0 and os.path.isfile(tmp_pdf) and os.path.getsize(tmp_pdf) > 0
            if ok:
                with open(tmp_pdf, "rb") as fh:
                    ok = fh.read(5) == b"%PDF-"
            if ok:
                os.replace(tmp_pdf, target_pdf)
            return {
                "compiled": ok,
                "typ_path": typ_path,
                "pdf_path": target_pdf if ok else None,
                "returncode": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "message": "Compiled successfully." if ok else (proc.stderr.strip() or "typst compile failed."),
            }
        except subprocess.TimeoutExpired:
            return {
                "compiled": False,
                "typ_path": typ_path,
                "pdf_path": None,
                "message": f"typst compile timed out after {timeout}s.",
            }
        except OSError as exc:
            return {
                "compiled": False,
                "typ_path": typ_path,
                "pdf_path": None,
                "message": f"typst compile OS error: {exc}",
            }
        finally:
            if os.path.exists(tmp_pdf):
                try:
                    os.unlink(tmp_pdf)
                except OSError as rm_exc:
                    log_suppressed(_logger, f"Failed removing temp typst PDF {tmp_pdf}", rm_exc)

    @classmethod
    def export_typst(
        cls,
        content: str,
        output_path: Optional[str] = None,
        *,
        title: str = "Manuscript",
        author: str = "Author",
        bibliography: Optional[str] = None,
        compile_pdf: bool = False,
        timeout: int = 30,
    ) -> Dict[str, Any]:
        """Converts content to Typst ``.typ``, saves atomically if ``output_path`` given, and optionally compiles PDF."""
        typ_source = cls.convert_markdown_to_typst(
            content,
            title=title,
            author=author,
            bibliography=bibliography,
        )
        result: Dict[str, Any] = {
            "typst": typ_source,
            "typ_path": output_path,
            "pdf_path": None,
            "compiled": False,
            "message": "Typst source generated.",
        }
        if output_path:
            atomic_write(output_path, typ_source)
            if compile_pdf:
                comp = cls.compile_typst(output_path, timeout=timeout)
                result.update(comp)
        return result

    @classmethod
    def export_project(
        cls,
        project: Any,
        output_path: Optional[str] = None,
        *,
        bibliography: Optional[str] = None,
        compile_pdf: bool = False,
        timeout: int = 30,
    ) -> Dict[str, Any]:
        """Concatenates all non-trash manuscript documents of ``project`` and exports to Typst."""
        chunks: List[str] = []
        items_map = getattr(project, "items", {}) or {}
        ordered_ids: List[str] = []

        visited: set = set()

        def _walk(ids: List[str]) -> None:
            for iid in ids:
                if iid in visited:
                    continue
                visited.add(iid)
                item = items_map.get(iid)
                if item is None or getattr(item, "type", "") == "trash":
                    continue
                if hasattr(project, "is_in_trash") and project.is_in_trash(iid):
                    continue
                ordered_ids.append(iid)
                _walk(getattr(item, "children", []) or [])

        roots = getattr(project, "root_item_ids", None)
        if roots:
            _walk(list(roots))
        else:
            ordered_ids = [
                iid for iid, it in items_map.items()
                if getattr(it, "type", "") != "trash"
            ]

        for iid in ordered_ids:
            item = items_map[iid]
            if getattr(item, "type", "") in ("folder", "trash", "character", "location", "research"):
                continue
            if getattr(item, "is_unused", False):
                continue
            txt = project.get_text(iid) if hasattr(project, "get_text") else ""
            if txt and txt.strip():
                chunks.append(txt.strip())

        combined = "\n\n".join(chunks)
        return cls.export_typst(
            combined,
            output_path=output_path,
            title=getattr(project, "title", "Manuscript"),
            author=getattr(project, "author", "Author"),
            bibliography=bibliography,
            compile_pdf=compile_pdf,
            timeout=timeout,
        )
