"""
Dual-Engine Academic Compiler for Multi-Writer.
Compiles a single Overleaf .zip archive, modular LaTeX directory, or standalone .tex
source into BOTH an Overleaf-identical LaTeX PDF (with hardened TeX flags and
automatic nomenclature makeindex fallback) and an ISO/IEC 29500 native Microsoft
Word (.docx) document, then certifies OpenXML compliance and PDF <-> DOCX parity.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional

from multiwriter.parser.overleaf_project import (
    OverleafProject,
    find_main_tex,
    is_chapter_based_documentclass,
    load_overleaf_project,
    safe_extract_zip,
)
from multiwriter.parser.latex_ast import (
    parse_latex_document,
    parse_latex_table_block_rich,
    strip_nested_subfloats,
)
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity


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
    env = os.environ.copy()
    env["openin_any"] = "p"
    env["openout_any"] = "p"
    local_bin = os.path.expanduser("~/.local/bin")
    if os.path.isdir(local_bin) and local_bin not in env.get("PATH", "").split(":"):
        env["PATH"] = f"{local_bin}:{env.get('PATH', '')}"
    texmf = os.path.join(project_dir, ".texmf")
    if os.path.isdir(texmf):
        prev_tex = env.get("TEXINPUTS", "")
        env["TEXINPUTS"] = f".:./.texmf//:{prev_tex}"
        prev_idx = env.get("INDEXSTYLE", "")
        env["INDEXSTYLE"] = f".:./.texmf//:{prev_idx}"
    return env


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


def compile_overleaf_pdf(
    source_path: str,
    output_pdf: str,
    work_dir: Optional[str] = None,
    timeout_sec: int = 300,
    allow_trusted_rc: bool = False,
) -> Dict[str, Any]:
    """Compile an Overleaf .zip / directory / .tex into PDF via hardened latexmk (or pdflatex+biber+makeindex).

    Security defaults:
      - `allow_trusted_rc=False`: strips `latexmkrc`/`.latexmkrc` inside temporary build dirs and passes `-norc`.
      - Always passes `-no-shell-escape` and `--` before TeX filenames (`pdflatex` / `-pdflatex` template).
      - Always sets `openin_any=p` and `openout_any=p` in subprocess env.
      - Automatically invokes `makeindex -s nomencl.ist` when `.nlo` is produced without `.latexmkrc`.
    """
    result: Dict[str, Any] = {
        "source": os.path.abspath(source_path),
        "pdf_path": os.path.abspath(output_pdf),
        "aux_path": None,
        "passed": False,
        "engine": None,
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

        latexmk_bin = shutil.which("latexmk", path=env["PATH"])
        pdflatex_bin = shutil.which("pdflatex", path=env["PATH"])
        biber_bin = shutil.which("biber", path=env["PATH"])
        makeindex_bin = shutil.which("makeindex", path=env["PATH"])

        if latexmk_bin:
            result["engine"] = "latexmk"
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
        elif pdflatex_bin:
            result["engine"] = "pdflatex"
            base_cmd = _build_pdflatex_cmd(pdflatex_bin, tex_name)
            result["command"] = base_cmd
            proc = subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            if biber_bin and os.path.isfile(os.path.join(tex_dir, f"{stem}.bcf")):
                subprocess.run([biber_bin, "--", stem], cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            _run_nomencl_makeindex(makeindex_bin, tex_dir, stem, env, timeout_sec)
            subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            proc = subprocess.run(base_cmd, cwd=tex_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            result["returncode"] = proc.returncode
        else:
            result["error"] = "Neither latexmk nor pdflatex is installed on PATH."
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

    builder = DocxBuilder(
        title=title_override or project.title,
        project_root=project.root_dir,
        graphics_extensions=project.graphics_extensions,
        graphics_paths=project.graphics_paths,
        render_dpi=render_dpi,
    )

    try:
        elements = parse_latex_document(project.expanded_body)
        chapter_based = is_chapter_based_documentclass(project.documentclass, project.expanded_body)

        bib_db = project.bib_db
        label_map = dict(project.label_map)
        nameref_map = dict(project.nameref_map)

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
            "equations": 0,
            "omml_equations": 0,
            "callouts": 0,
            "code_blocks": 0,
            "lists": 0,
            "nomenclature_entries": len(project.nomenclature_entries),
            "unique_citations": 0,
            "bib_entries_loaded": len(bib_db),
            "labels_resolved": len(label_map),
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
                )
                stats["headings"] += 1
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
) -> Dict[str, Any]:
    """Compile a single Overleaf .zip / LaTeX project into BOTH PDF and DOCX and certify parity."""
    os.makedirs(output_dir, exist_ok=True)
    out_stem = stem or os.path.splitext(os.path.basename(source_path))[0]
    pdf_out = os.path.join(output_dir, f"{out_stem}.pdf")
    docx_out = os.path.join(output_dir, f"{out_stem}.docx")
    report_json = os.path.join(output_dir, f"{out_stem}_parity_report.json")

    with tempfile.TemporaryDirectory(prefix="multiwriter_dual_") as build_tmp:
        pdf_res = compile_overleaf_pdf(
            source_path,
            pdf_out,
            work_dir=build_tmp,
            timeout_sec=timeout_sec,
            allow_trusted_rc=allow_trusted_rc,
        )
        docx_res = compile_overleaf_docx(
            source_path,
            docx_out,
            aux_path=pdf_res.get("aux_path"),
            render_dpi=render_dpi,
        )

    openxml_res = audit_openxml_compliance(docx_out)
    parity_res = audit_pdf_docx_parity(pdf_out, docx_out) if pdf_res.get("passed") else {"passed": False, "findings": ["PDF compilation failed"]}

    summary = {
        "source": os.path.abspath(source_path),
        "output_dir": os.path.abspath(output_dir),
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
