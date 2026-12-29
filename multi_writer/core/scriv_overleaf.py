"""
Multi-Writer — BookSpine ↔ TeXAtelier: Lossless Bidirectional `.scriv` ↔ Overleaf `.zip` Mapper
================================================================================================
Module:       multi_writer.core.scriv_overleaf
Layer:        Core — BookSpine / TeXAtelier Structural Interchange
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only + `multi_writer.core.scrivener_io`,
              `multiwriter.parser.overleaf_project`

Purpose:
    Provides lossless bidirectional structural mapping between Scrivener 2/3
    (`.scriv` / `.scrivx` / `.scriv.zip`) binder hierarchies and modular
    Overleaf LaTeX `.zip` projects (`main.tex`, `preamble.tex`, `frontmatter/`,
    `chapters/`, `appendices/`, `figures/`, `tables/`, `references.bib`,
    `unused/`, `research/`, `.scriv_metadata.json`).

Mapping Modes:
    - `academic`: Folders -> `\\chapter{}`; nested Text items -> `\\section{}` /
      `\\subsection{}` / `\\subsubsection{}` files via `\\input{}`.
    - `fiction`: Folders -> `\\chapter{}`; nested Text items -> scene files
      joined by `\\scenebreak` (`* * *`) without numbered section headings.
    - `auto`: Auto-detects `academic` vs `fiction` from binder structure,
      citations, equations, and scene markers.

Security & Lossless Round-Trip Invariants:
    - Rejects XXE/DTD XML declarations, Zip-Slip path traversal, symlink escapes,
      and excessive binder nesting depth (>64) fail-closed.
    - Isolates Overleaf build infrastructure (`main.tex`, `preamble.tex`, `.cls`,
      `.sty`, `latexmkrc`) strictly inside `Research/LaTeX-Build/` (`Files/LaTeX-Build/`)
      so LaTeX preambles never pollute Draft word counts yet restore verbatim on round-trip.
    - Excludes Scrivener `Trash` completely from Overleaf exports.
    - Preserves Scrivener UUIDs, synopses, notes, labels, statuses, word targets,
      and `IncludeInCompile=No` flags in `.scriv_metadata.json`.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import xml.etree.ElementTree as _stdlib_ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from .logging_utils import get_logger, log_suppressed
from .recovery import atomic_write
from .scrivener_io import (
    _MAX_BINDER_DEPTH,
    _parse_xml_safe,
    _sanitize_xml_text,
    markdown_to_rtf,
    rtf_to_markdown,
)
from .security import SecurityError

_logger = get_logger("core.scriv_overleaf")

META_SIDECAR_NAME = ".scriv_metadata.json"
VALID_MODES = ("auto", "academic", "fiction")

_FRONTMATTER_NAMES = {
    "front matter",
    "frontmatter",
    "preliminaries",
    "title page",
    "abstract",
    "acknowledgements",
    "acknowledgments",
    "dedication",
    "preface",
    "declaration",
    "nomenclature",
    "abbreviations",
}

_LATEX_SPECIAL_RE = re.compile(r"([\\&%$#_{}~^])")


def _latex_escape(text: str) -> str:
    repl = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return _LATEX_SPECIAL_RE.sub(lambda m: repl[m.group(1)], text or "")


def _slugify(raw: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (raw or "").strip().lower()).strip("_")[:48]
    return slug or fallback


def _is_frontmatter_name(title: str) -> bool:
    low = (title or "").strip().lower()
    return low in _FRONTMATTER_NAMES or low.startswith(("front matter", "frontmatter"))


def _is_appendix_name(title: str) -> bool:
    low = (title or "").strip().lower()
    return low in ("appendix", "appendices", "back matter", "backmatter") or low.startswith(
        ("appendix ", "appendices", "supplementary")
    )


def _is_latex_build_path(rel: str) -> bool:
    low = rel.lower()
    base = low.rsplit("/", 1)[-1]
    return (
        base in ("preamble.tex", "latexmkrc", ".latexmkrc", "makefile")
        or low.endswith((".cls", ".sty", ".bst", ".csl", ".def", ".clo"))
        or low.startswith("texmf/")
    )


def _is_figure_asset(rel: str) -> bool:
    low = rel.lower()
    return low.endswith((".png", ".jpg", ".jpeg", ".svg", ".eps")) or (
        low.endswith(".pdf") and ("fig" in low or low.startswith("images/"))
    )


def _is_table_asset(rel: str) -> bool:
    low = rel.lower()
    return low.endswith((".csv", ".tsv")) or (low.startswith("tables/") and low.endswith(".tex"))


def _is_bib_asset(rel: str) -> bool:
    low = rel.lower()
    return low.endswith((".bib", ".ris"))


def _validate_rel_path(rel: str) -> str:
    cleaned = rel.replace("\\", "/")
    if not cleaned or "\x00" in cleaned or cleaned.startswith("/"):
        raise SecurityError(f"Unsafe relative path rejected: {rel!r}")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    parts = [p for p in cleaned.split("/") if p]
    if not parts or any(p == ".." for p in parts) or (parts and ":" in parts[0]):
        raise SecurityError(f"Path traversal rejected: {rel!r}")
    return "/".join(parts)


def _atomic_write_bytes(target: str, data: bytes) -> None:
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=parent or ".", delete=False, suffix=".tmp") as tf:
        tmp_path = tf.name
        tf.write(data)
    try:
        os.replace(tmp_path, target)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError as exc:
                log_suppressed(_logger, "Temporary binary file cleanup skipped", exc)


def _safe_join(root_dir: str, rel: str) -> str:
    norm = _validate_rel_path(rel)
    real_root = os.path.realpath(os.path.abspath(root_dir))
    target = os.path.realpath(os.path.abspath(os.path.join(real_root, norm)))
    if os.path.commonpath([real_root, target]) != real_root:
        raise SecurityError(f"Symlink or path escape blocked: {rel!r}")
    return target


def _md_to_latex_body(md: str) -> str:
    """Convert Markdown prose fragment cleanly to LaTeX body text."""
    text = (md or "").strip()
    if not text:
        return ""
    out_lines: List[str] = []
    in_code = False
    for raw_ln in text.splitlines():
        ln = raw_ln.rstrip()
        if ln.strip().startswith("```"):
            if not in_code:
                out_lines.append(r"\begin{verbatim}")
                in_code = True
            else:
                out_lines.append(r"\end{verbatim}")
                in_code = False
            continue
        if in_code:
            out_lines.append(ln)
            continue
        stripped = ln.strip()
        if not stripped:
            out_lines.append("")
            continue
        m_h = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m_h:
            lvl = len(m_h.group(1))
            cmd = {1: "section", 2: "subsection", 3: "subsubsection"}.get(lvl, "paragraph")
            out_lines.append(f"\\{cmd}{{{_latex_escape(m_h.group(2).strip())}}}")
            continue
        # Convert inline Markdown formatting while preserving explicit LaTeX commands & math
        line_tex = stripped
        line_tex = re.sub(r"\[@([A-Za-z0-9_:-]+)\]", r"\\cite{\1}", line_tex)
        line_tex = re.sub(r"\*\*([^*]+)\*\*", r"\\textbf{\1}", line_tex)
        line_tex = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\\textit{\1}", line_tex)
        line_tex = re.sub(r"`([^`\n]+)`", r"\\texttt{\1}", line_tex)
        out_lines.append(line_tex)
    if in_code:
        out_lines.append(r"\end{verbatim}")
    return "\n".join(out_lines).strip()


def _latex_body_to_md(tex: str) -> str:
    """Convert LaTeX body fragment back to clean Markdown prose."""
    kept: List[str] = []
    for raw_ln in (tex or "").splitlines():
        t = raw_ln.strip()
        if (
            t.startswith("% @scriv-")
            or t.startswith(r"\chapter{")
            or t.startswith(r"\chapter*{")
            or t.startswith(r"\addcontentsline{")
            or t.startswith(r"\section{")
            or t.startswith(r"\subsection{")
            or t.startswith(r"\subsubsection{")
            or t.startswith(r"\input{")
            or t.startswith(r"\include{")
            or t == r"\scenebreak"
            or t.startswith(r"% \input{unused/")
        ):
            continue
        kept.append(raw_ln)
    body = "\n".join(kept).strip()
    body = re.sub(r"\\textbf\{([^{}]*)\}", r"**\1**", body)
    body = re.sub(r"\\textit\{([^{}]*)\}", r"*\1*", body)
    body = re.sub(r"\\emph\{([^{}]*)\}", r"*\1*", body)
    body = re.sub(r"\\texttt\{([^{}]*)\}", r"`\1`", body)
    body = re.sub(r"\\(?:parencite|textcite|citep|citet|cite)\{([^{}]+)\}", r"[@\1]", body)
    body = re.sub(r"\\([&%$#_])", r"\1", body)
    return body.strip()


@dataclass
class ScrivTreeNode:
    uuid: str
    item_type: str
    title: str
    include_in_compile: bool = True
    synopsis: str = ""
    notes: str = ""
    label: str = ""
    status: str = ""
    target_words: int = 0
    markdown: str = ""
    children: List["ScrivTreeNode"] = field(default_factory=list)


@dataclass
class ScrivProjectTree:
    title: str = "Manuscript"
    draft: List[ScrivTreeNode] = field(default_factory=list)
    research: List[ScrivTreeNode] = field(default_factory=list)
    trash: List[ScrivTreeNode] = field(default_factory=list)
    latex_build_files: List[Tuple[str, bytes]] = field(default_factory=list)
    research_binary_files: List[Tuple[str, bytes]] = field(default_factory=list)


def _read_dir_files_safe(root_dir: str) -> List[Tuple[str, bytes]]:
    real_root = os.path.realpath(os.path.abspath(root_dir))
    files: List[Tuple[str, bytes]] = []
    for dirpath, dirnames, filenames in os.walk(real_root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        for dn in list(dirnames):
            full_d = os.path.join(dirpath, dn)
            if os.path.islink(full_d):
                raise SecurityError(f"Symlink directory blocked inside package: {full_d}")
        for fn in filenames:
            full_f = os.path.join(dirpath, fn)
            if os.path.islink(full_f):
                raise SecurityError(f"Symlink file blocked inside package: {full_f}")
            rel = os.path.relpath(full_f, real_root).replace("\\", "/")
            _validate_rel_path(rel)
            with open(full_f, "rb") as fh:
                files.append((rel, fh.read()))
    return files


def _strip_dot_slash(p: str) -> str:
    s = p.replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def _load_scriv_tree_from_files(files: List[Tuple[str, bytes]]) -> ScrivProjectTree:
    normalized: List[Tuple[str, bytes]] = []
    for raw_p, data in files:
        norm_p = _strip_dot_slash(raw_p)
        if not norm_p or norm_p.endswith("/"):
            continue
        _validate_rel_path(norm_p)
        low = norm_p.lower()
        if low.startswith("__macosx/") or "/__macosx/" in low or norm_p.rsplit("/", 1)[-1].startswith("._"):
            continue
        normalized.append((norm_p, data))

    scrivx_cands = [
        (p.count("/"), p, d) for p, d in normalized if p.lower().endswith(".scrivx")
    ]
    scrivx_cands.sort(key=lambda t: (t[0], t[1]))
    if not scrivx_cands:
        raise FileNotFoundError("No .scrivx manifest found in Scrivener project.")

    _, sx_path, sx_bytes = scrivx_cands[0]
    prefix = sx_path.rsplit("/", 1)[0] + "/" if "/" in sx_path else ""
    prefix_low = prefix.lower()
    lookup: Dict[str, bytes] = {p.lower(): d for p, d in normalized}

    root_el = _parse_xml_safe(sx_bytes.decode("utf-8", errors="replace"))
    binder_el = root_el.find("Binder")
    if binder_el is None:
        binder_el = root_el

    def parse_el(el: _stdlib_ET.Element, depth: int) -> ScrivTreeNode:
        if depth > _MAX_BINDER_DEPTH:
            raise ValueError(f"Scrivener binder nesting exceeds {_MAX_BINDER_DEPTH}")
        stype = (el.attrib.get("Type") or "Text").strip()
        uid = (el.attrib.get("UUID") or el.attrib.get("ID") or "").strip()
        title = (el.findtext("Title") or uid or "Untitled").strip()
        meta_el = el.find("MetaData")
        inc_txt = (meta_el.findtext("IncludeInCompile") if meta_el is not None else None) or "Yes"
        include_in_compile = inc_txt.strip().lower() not in ("no", "false", "0")
        label = (meta_el.findtext("Label") or meta_el.findtext("LabelID") or "").strip() if meta_el is not None else ""
        status = (meta_el.findtext("Status") or meta_el.findtext("StatusID") or "").strip() if meta_el is not None else ""
        tw_txt = (el.findtext("TextSettings/Target") or el.findtext("MetaData/Target") or "").strip()
        try:
            target_words = max(0, int(tw_txt)) if tw_txt else 0
        except ValueError:
            target_words = 0

        ul = uid.lower()
        raw_c = (
            lookup.get(f"{prefix_low}files/data/{ul}/content.rtf")
            or lookup.get(f"{prefix_low}files/docs/{ul}.rtf")
        )
        if raw_c is not None:
            md = rtf_to_markdown(raw_c)
        else:
            raw_t = (
                lookup.get(f"{prefix_low}files/data/{ul}/content.txt")
                or lookup.get(f"{prefix_low}files/docs/{ul}.txt")
            )
            md = raw_t.decode("utf-8", errors="replace").strip() if raw_t is not None else ""

        raw_s = (
            lookup.get(f"{prefix_low}files/data/{ul}/synopsis.txt")
            or lookup.get(f"{prefix_low}files/docs/{ul}_synopsis.txt")
        )
        synopsis = (
            raw_s.decode("utf-8", errors="replace").strip()
            if raw_s is not None
            else (el.findtext("Synopsis") or el.findtext("MetaData/Synopsis") or "").strip()
        )
        raw_n = (
            lookup.get(f"{prefix_low}files/data/{ul}/notes.rtf")
            or lookup.get(f"{prefix_low}files/docs/{ul}_notes.rtf")
        )
        if raw_n is not None:
            notes = rtf_to_markdown(raw_n)
        else:
            raw_nt = lookup.get(f"{prefix_low}files/data/{ul}/notes.txt")
            notes = (
                raw_nt.decode("utf-8", errors="replace").strip()
                if raw_nt is not None
                else (el.findtext("Notes") or el.findtext("MetaData/Notes") or "").strip()
            )

        children: List[ScrivTreeNode] = []
        ch_el = el.find("Children")
        if ch_el is not None:
            for c in ch_el.findall("BinderItem"):
                children.append(parse_el(c, depth + 1))

        return ScrivTreeNode(
            uuid=uid or f"NODE-{depth}",
            item_type=stype,
            title=title,
            include_in_compile=include_in_compile,
            synopsis=synopsis,
            notes=notes,
            label=label,
            status=status,
            target_words=target_words,
            markdown=md,
            children=children,
        )

    tree = ScrivProjectTree(title=Path(sx_path).stem or "Manuscript")
    for top in binder_el.findall("BinderItem"):
        node = parse_el(top, 0)
        if node.item_type == "DraftFolder":
            if node.title and node.title.lower() not in ("draft", "manuscript"):
                tree.title = node.title
            tree.draft.extend(node.children)
        elif node.item_type == "ResearchFolder":
            tree.research.extend(node.children)
        elif node.item_type == "TrashFolder":
            tree.trash.extend(node.children)
        else:
            tree.draft.append(node)

    build_prefix = f"{prefix_low}files/latex-build/"
    res_prefix = f"{prefix_low}files/research/"
    for p, data in normalized:
        low = p.lower()
        if low.startswith(build_prefix):
            rel = p[len(build_prefix) :]
            if rel:
                tree.latex_build_files.append((rel, data))
        elif low.startswith(res_prefix):
            rel = p[len(res_prefix) :]
            if rel:
                tree.research_binary_files.append((rel, data))

    return tree


def load_scriv_project_tree(scriv_path: Union[str, os.PathLike]) -> ScrivProjectTree:
    """Load a full nested `ScrivProjectTree` from a `.scriv` dir, `.scrivx` file, or `.scriv.zip`."""
    abs_p = os.path.abspath(os.fspath(scriv_path))
    if os.path.isfile(abs_p):
        low = abs_p.lower()
        if low.endswith(".zip"):
            files: List[Tuple[str, bytes]] = []
            with zipfile.ZipFile(abs_p, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    _validate_rel_path(info.filename)
                    files.append((info.filename, zf.read(info)))
            return _load_scriv_tree_from_files(files)
        if low.endswith(".scrivx"):
            parent = os.path.dirname(abs_p)
            if os.path.isdir(os.path.join(parent, "Files")):
                return _load_scriv_tree_from_files(_read_dir_files_safe(parent))
            with open(abs_p, "rb") as fh:
                return _load_scriv_tree_from_files([(os.path.basename(abs_p), fh.read())])
    if os.path.isdir(abs_p):
        return _load_scriv_tree_from_files(_read_dir_files_safe(abs_p))
    raise FileNotFoundError(f"Scrivener source not found: {abs_p}")


def _detect_scriv_mode(tree: ScrivProjectTree) -> str:
    acad = 0
    fict = 0

    def walk(nodes: List[ScrivTreeNode]) -> None:
        nonlocal acad, fict
        for n in nodes:
            if _is_frontmatter_name(n.title) or _is_appendix_name(n.title):
                acad += 3
            lt = n.title.lower()
            if any(k in lt for k in ("methods", "results", "discussion", "literature", "references")):
                acad += 2
            if any(k in lt for k in ("scene", "prologue", "epilogue")):
                fict += 2
            if any(tok in n.markdown for tok in ("[@", r"\cite", "$$", r"\begin{equation", r"\begin{table")):
                acad += 3
            if '"' in n.markdown or "\u201c" in n.markdown:
                fict += 1
            walk(n.children)

    walk(tree.draft)
    if tree.latex_build_files or any(_is_bib_asset(p) or _is_table_asset(p) for p, _ in tree.research_binary_files):
        acad += 3
    return "fiction" if fict > acad else "academic"


def export_scriv_project_tree(tree: ScrivProjectTree, out_scriv_dir: Union[str, os.PathLike]) -> List[str]:
    """Write a complete hierarchical `ScrivProjectTree` to a Scrivener 3 `.scriv` directory."""
    abs_out = os.path.abspath(os.fspath(out_scriv_dir))
    os.makedirs(os.path.join(abs_out, "Files", "Data"), exist_ok=True)
    stem = Path(abs_out).stem or "project"
    written: List[str] = []

    def write_node(node: ScrivTreeNode, parent_el: _stdlib_ET.Element) -> None:
        if node.markdown.strip() or node.item_type == "Text":
            rel = f"Files/Data/{node.uuid}/content.rtf"
            target = _safe_join(abs_out, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            atomic_write(target, markdown_to_rtf(node.markdown))
            written.append(rel)
        if node.synopsis.strip():
            rel = f"Files/Data/{node.uuid}/synopsis.txt"
            target = _safe_join(abs_out, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            atomic_write(target, node.synopsis)
            written.append(rel)
        if node.notes.strip():
            rel = f"Files/Data/{node.uuid}/notes.rtf"
            target = _safe_join(abs_out, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            atomic_write(target, markdown_to_rtf(node.notes))
            written.append(rel)

        bi = _stdlib_ET.SubElement(
            parent_el,
            "BinderItem",
            {"UUID": _sanitize_xml_text(node.uuid), "Type": _sanitize_xml_text(node.item_type)},
        )
        t_el = _stdlib_ET.SubElement(bi, "Title")
        t_el.text = _sanitize_xml_text(node.title)
        m_el = _stdlib_ET.SubElement(bi, "MetaData")
        inc_el = _stdlib_ET.SubElement(m_el, "IncludeInCompile")
        inc_el.text = "Yes" if node.include_in_compile else "No"
        if node.label:
            l_el = _stdlib_ET.SubElement(m_el, "Label")
            l_el.text = _sanitize_xml_text(node.label)
        if node.status:
            s_el = _stdlib_ET.SubElement(m_el, "Status")
            s_el.text = _sanitize_xml_text(node.status)
        if node.target_words > 0:
            tw_el = _stdlib_ET.SubElement(m_el, "Target", {"Type": "Words"})
            tw_el.text = str(node.target_words)
        if node.children:
            ch_el = _stdlib_ET.SubElement(bi, "Children")
            for c in node.children:
                write_node(c, ch_el)

    root = _stdlib_ET.Element(
        "ScrivenerProject",
        {"Identifier": "MULTIWRITER-SCRIV-3", "Version": "2.0", "Creator": "Multi-Writer"},
    )
    binder = _stdlib_ET.SubElement(root, "Binder")

    draft_item = _stdlib_ET.SubElement(binder, "BinderItem", {"UUID": "DRAFT-FOLDER", "Type": "DraftFolder"})
    _stdlib_ET.SubElement(draft_item, "Title").text = _sanitize_xml_text(tree.title or "Manuscript")
    draft_ch = _stdlib_ET.SubElement(draft_item, "Children")
    for n in tree.draft:
        write_node(n, draft_ch)

    res_item = _stdlib_ET.SubElement(binder, "BinderItem", {"UUID": "RESEARCH-FOLDER", "Type": "ResearchFolder"})
    _stdlib_ET.SubElement(res_item, "Title").text = "Research"
    res_ch = _stdlib_ET.SubElement(res_item, "Children")
    for n in tree.research:
        write_node(n, res_ch)

    trash_item = _stdlib_ET.SubElement(binder, "BinderItem", {"UUID": "TRASH-FOLDER", "Type": "TrashFolder"})
    _stdlib_ET.SubElement(trash_item, "Title").text = "Trash"
    trash_ch = _stdlib_ET.SubElement(trash_item, "Children")
    for n in tree.trash:
        write_node(n, trash_ch)

    for rel, data in tree.latex_build_files:
        out_rel = f"Files/LaTeX-Build/{_validate_rel_path(rel)}"
        target = _safe_join(abs_out, out_rel)
        _atomic_write_bytes(target, data)
        written.append(out_rel)

    for rel, data in tree.research_binary_files:
        out_rel = f"Files/Research/{_validate_rel_path(rel)}"
        target = _safe_join(abs_out, out_rel)
        _atomic_write_bytes(target, data)
        written.append(out_rel)

    xml_str = '<?xml version="1.0" encoding="UTF-8"?>\n' + _stdlib_ET.tostring(root, encoding="unicode")
    scrivx_rel = f"{stem}.scrivx"
    atomic_write(_safe_join(abs_out, scrivx_rel), xml_str)
    written.append(scrivx_rel)
    return written


class ScrivenerOverleafMapper:
    """Lossless bidirectional `.scriv` <-> Overleaf `.zip` structural mapper."""

    @staticmethod
    def scriv_to_overleaf_zip(
        scriv_path: Union[str, os.PathLike],
        out_zip_path: Union[str, os.PathLike],
        *,
        mode: str = "auto",
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        mode_norm = (mode or "auto").strip().lower()
        if mode_norm not in VALID_MODES:
            raise ValueError(f"Unsupported mode {mode!r}; expected one of {VALID_MODES}")

        tree = load_scriv_project_tree(scriv_path)
        if title:
            tree.title = title.strip()
        resolved_mode = _detect_scriv_mode(tree) if mode_norm == "auto" else mode_norm

        zip_files: Dict[str, bytes] = {}
        meta_nodes: List[Dict[str, Any]] = []
        frontmatter_inputs: List[str] = []
        chapter_inputs: List[str] = []
        appendix_inputs: List[str] = []
        counts = {
            "chapters": 0,
            "scenes": 0,
            "frontmatter_items": 0,
            "appendix_items": 0,
            "research_assets": 0,
            "latex_build_files": 0,
            "excluded_items": 0,
        }

        def record_meta(node: ScrivTreeNode, parent_uuid: str, rel_path: str, zone: str) -> None:
            meta_nodes.append(
                {
                    "uuid": node.uuid,
                    "parent_uuid": parent_uuid,
                    "path": rel_path,
                    "zone": zone,
                    "title": node.title,
                    "type": node.item_type,
                    "include_in_compile": bool(node.include_in_compile),
                    "synopsis": node.synopsis,
                    "notes": node.notes,
                    "label": node.label,
                    "status": node.status,
                    "target_words": int(node.target_words),
                }
            )

        has_custom_preamble = False
        has_custom_main = False
        for rel, data in tree.latex_build_files:
            clean = _validate_rel_path(rel)
            if clean.lower() == "preamble.tex":
                has_custom_preamble = True
            if clean.lower() == "main.tex":
                has_custom_main = True
            zip_files[clean] = data
            counts["latex_build_files"] += 1

        def emit_children(
            nodes: List[ScrivTreeNode],
            parent_uuid: str,
            parent_dir: str,
            depth: int,
            zone: str,
            parent_inputs: List[str],
        ) -> None:
            active_emitted = 0
            for idx, node in enumerate(nodes, start=1):
                prefix = f"scene{idx:02d}" if resolved_mode == "fiction" else f"sec{idx:02d}"
                slug = _slugify(node.title, prefix)
                if not node.include_in_compile:
                    rel = f"unused/{prefix}_{slug}.tex"
                    tex = (
                        f"% @scriv-uuid: {node.uuid}\n"
                        f"% @scriv-title: {node.title.replace(chr(10), ' ')}\n"
                        f"% [Excluded from Compile]\n"
                        f"{_md_to_latex_body(node.markdown)}\n"
                    )
                    zip_files[rel] = tex.encode("utf-8")
                    parent_inputs.append(f"% \\input{{{rel}}} % [Excluded from Compile]")
                    record_meta(node, parent_uuid, rel, "unused")
                    counts["excluded_items"] += 1
                    continue

                rel = f"{parent_dir}/{prefix}_{slug}.tex"
                parts = [f"% @scriv-uuid: {node.uuid}"]
                if resolved_mode == "fiction":
                    parts.append(f"% @scriv-scene: {node.title.replace(chr(10), ' ')}")
                else:
                    cmd = "section" if depth <= 1 else ("subsection" if depth == 2 else "subsubsection")
                    parts.append(f"\\{cmd}{{{_latex_escape(node.title)}}}\n")
                body = _md_to_latex_body(node.markdown)
                if body:
                    parts.append(body)
                if node.children:
                    sub_inputs: List[str] = []
                    emit_children(
                        node.children,
                        node.uuid,
                        f"{parent_dir}/{prefix}_{slug}",
                        depth + 1,
                        zone,
                        sub_inputs,
                    )
                    if sub_inputs:
                        parts.append("\n" + "\n".join(sub_inputs))
                zip_files[rel] = ("\n".join(parts).rstrip() + "\n").encode("utf-8")
                if resolved_mode == "fiction" and active_emitted > 0:
                    parent_inputs.append(r"\scenebreak")
                no_ext = rel[:-4] if rel.endswith(".tex") else rel
                parent_inputs.append(f"\\input{{{no_ext}}}")
                record_meta(node, parent_uuid, rel, zone)
                counts["scenes"] += 1
                active_emitted += 1

        ch_idx = 0
        fm_idx = 0
        app_idx = 0
        for node in tree.draft:
            if not node.include_in_compile:
                slug = _slugify(node.title, "excluded")
                rel = f"unused/item_{slug}.tex"
                tex = (
                    f"% @scriv-uuid: {node.uuid}\n"
                    f"% @scriv-title: {node.title.replace(chr(10), ' ')}\n"
                    f"% [Excluded from Compile]\n"
                    f"{_md_to_latex_body(node.markdown)}\n"
                )
                zip_files[rel] = tex.encode("utf-8")
                chapter_inputs.append(f"% \\input{{{rel}}} % [Excluded from Compile]")
                record_meta(node, "DRAFT-FOLDER", rel, "unused")
                counts["excluded_items"] += 1
                continue

            if _is_frontmatter_name(node.title):
                items = node.children if node.children else [node]
                parent_id = node.uuid if node.children else "DRAFT-FOLDER"
                if node.children:
                    record_meta(node, "DRAFT-FOLDER", "frontmatter", "frontmatter_folder")
                for child in items:
                    fm_idx += 1
                    slug = _slugify(child.title, f"front{fm_idx:02d}")
                    rel = f"frontmatter/{fm_idx:02d}_{slug}.tex"
                    esc_t = _latex_escape(child.title)
                    tex = (
                        f"% @scriv-uuid: {child.uuid}\n"
                        f"\\chapter*{{{esc_t}}}\n"
                        f"\\addcontentsline{{toc}}{{chapter}}{{{esc_t}}}\n\n"
                        f"{_md_to_latex_body(child.markdown)}\n"
                    )
                    zip_files[rel] = tex.encode("utf-8")
                    frontmatter_inputs.append(f"\\input{{{rel[:-4]}}}")
                    record_meta(child, parent_id, rel, "frontmatter")
                    counts["frontmatter_items"] += 1
                continue

            if _is_appendix_name(node.title):
                items = node.children if node.children else [node]
                parent_id = node.uuid if node.children else "DRAFT-FOLDER"
                if node.children:
                    record_meta(node, "DRAFT-FOLDER", "appendices", "appendix_folder")
                for child in items:
                    app_idx += 1
                    slug = _slugify(child.title, f"app{app_idx:02d}")
                    rel = f"appendices/app{app_idx:02d}_{slug}.tex"
                    parts = [
                        f"% @scriv-uuid: {child.uuid}",
                        f"\\chapter{{{_latex_escape(child.title)}}}\n",
                    ]
                    body = _md_to_latex_body(child.markdown)
                    if body:
                        parts.append(body)
                    if child.children:
                        sub_in: List[str] = []
                        emit_children(
                            child.children,
                            child.uuid,
                            f"appendices/app{app_idx:02d}_{slug}",
                            1,
                            "appendix",
                            sub_in,
                        )
                        if sub_in:
                            parts.append("\n" + "\n".join(sub_in))
                    zip_files[rel] = ("\n".join(parts).rstrip() + "\n").encode("utf-8")
                    appendix_inputs.append(f"\\input{{{rel[:-4]}}}")
                    record_meta(child, parent_id, rel, "appendix")
                    counts["appendix_items"] += 1
                continue

            ch_idx += 1
            slug = _slugify(node.title, f"ch{ch_idx:02d}")
            rel = f"chapters/ch{ch_idx:02d}_{slug}.tex"
            parts = [
                f"% @scriv-uuid: {node.uuid}",
                f"\\chapter{{{_latex_escape(node.title)}}}",
            ]
            body = _md_to_latex_body(node.markdown)
            if body:
                parts.append("\n" + body)
            if node.children:
                sub_in = []
                emit_children(
                    node.children,
                    node.uuid,
                    f"chapters/ch{ch_idx:02d}_{slug}",
                    1,
                    "scene",
                    sub_in,
                )
                if sub_in:
                    parts.append("\n" + "\n".join(sub_in))
            zip_files[rel] = ("\n".join(parts).rstrip() + "\n").encode("utf-8")
            chapter_inputs.append(f"\\include{{{rel[:-4]}}}")
            record_meta(node, "DRAFT-FOLDER", rel, "chapter")
            counts["chapters"] += 1

        has_bib = False
        for rel, data in tree.research_binary_files:
            clean = _validate_rel_path(rel)
            if _is_bib_asset(clean):
                has_bib = True
            zip_files[clean] = data
            counts["research_assets"] += 1

        note_idx = 0

        def walk_research(nodes: List[ScrivTreeNode]) -> None:
            nonlocal note_idx, has_bib
            for n in nodes:
                if n.title.lower() == "latex-build":
                    continue
                if n.markdown.strip():
                    note_idx += 1
                    if n.title.lower().endswith(".bib") or n.markdown.lstrip().startswith("@"):
                        rel = n.title if n.title.lower().endswith(".bib") else "references.bib"
                        zip_files[rel] = n.markdown.encode("utf-8")
                        has_bib = True
                        record_meta(n, "RESEARCH-FOLDER", rel, "bibliography")
                    else:
                        slug = _slugify(n.title, f"note{note_idx:02d}")
                        rel = f"research/{note_idx:02d}_{slug}.md"
                        zip_files[rel] = n.markdown.encode("utf-8")
                        record_meta(n, "RESEARCH-FOLDER", rel, "research")
                    counts["research_assets"] += 1
                walk_research(n.children)

        walk_research(tree.research)

        if not has_custom_preamble:
            pre = [
                "% Generated by Multi-Writer BookSpine <-> Overleaf Structural Mapper",
                r"\usepackage[utf8]{inputenc}",
                r"\usepackage[T1]{fontenc}",
                r"\usepackage{graphicx}",
                r"\usepackage{booktabs}",
                r"\usepackage{amsmath,amssymb}",
                r"\usepackage{pdflscape}",
                r"\usepackage{hyperref}",
                r"\graphicspath{{figures/}}",
            ]
            if resolved_mode == "fiction":
                pre.append(r"\newcommand{\scenebreak}{\par\bigskip\centerline{* * *}\bigskip\par}")
            if has_bib:
                pre.append(r"\usepackage[backend=biber]{biblatex}")
                pre.append(r"\addbibresource{references.bib}")
            zip_files["preamble.tex"] = ("\n".join(pre) + "\n").encode("utf-8")
            counts["latex_build_files"] += 1

        if not has_custom_main:
            main_lines = [
                f"% Generated by Multi-Writer BookSpine <-> Overleaf Structural Mapper (mode={resolved_mode})",
                r"\documentclass[12pt,oneside]{book}",
                r"\input{preamble}",
                f"\\title{{{_latex_escape(tree.title or 'Manuscript')}}}",
                r"\begin{document}",
                "",
                r"\frontmatter",
                r"\maketitle",
                r"\tableofcontents",
                *frontmatter_inputs,
                "",
                r"\mainmatter",
                *chapter_inputs,
            ]
            if appendix_inputs:
                main_lines.extend(["", r"\appendix", *appendix_inputs])
            if has_bib:
                main_lines.extend(["", r"\backmatter", r"\printbibliography"])
            main_lines.extend(["", r"\end{document}", ""])
            zip_files["main.tex"] = "\n".join(main_lines).encode("utf-8")

        meta_payload = {
            "schema": "scriv-overleaf/v1",
            "project_title": tree.title or "Manuscript",
            "mode": resolved_mode,
            "nodes": meta_nodes,
        }
        zip_files[META_SIDECAR_NAME] = (json.dumps(meta_payload, indent=2) + "\n").encode("utf-8")

        abs_out = os.path.abspath(os.fspath(out_zip_path))
        parent = os.path.dirname(abs_out)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=parent or ".", delete=False, suffix=".zip.tmp") as tf:
            tmp_zip = tf.name
        try:
            with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fname in sorted(zip_files.keys()):
                    zf.writestr(fname, zip_files[fname])
            os.replace(tmp_zip, abs_out)
        finally:
            if os.path.exists(tmp_zip):
                try:
                    os.unlink(tmp_zip)
                except OSError as exc:
                    log_suppressed(_logger, "Temporary zip cleanup skipped", exc)

        return {
            "direction": "scriv_to_overleaf",
            "mode": resolved_mode,
            "project_title": tree.title or "Manuscript",
            "output": abs_out,
            **counts,
            "metadata_preserved": True,
            "files_written": sorted(zip_files.keys()),
        }

    @staticmethod
    def overleaf_zip_to_scriv(
        overleaf_path: Union[str, os.PathLike],
        out_scriv_dir: Union[str, os.PathLike],
        *,
        mode: str = "auto",
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        mode_norm = (mode or "auto").strip().lower()
        if mode_norm not in VALID_MODES:
            raise ValueError(f"Unsupported mode {mode!r}; expected one of {VALID_MODES}")

        abs_in = os.path.abspath(os.fspath(overleaf_path))
        raw_files: List[Tuple[str, bytes]] = []
        if os.path.isfile(abs_in):
            with zipfile.ZipFile(abs_in, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    _validate_rel_path(info.filename)
                    raw_files.append((info.filename, zf.read(info)))
        elif os.path.isdir(abs_in):
            raw_files = _read_dir_files_safe(abs_in)
        else:
            raise FileNotFoundError(f"Overleaf source not found: {abs_in}")

        filtered = [
            (_strip_dot_slash(p), d)
            for p, d in raw_files
            if not p.lower().startswith("__macosx/") and "/__macosx/" not in p.lower()
        ]
        first_segs = {p.split("/", 1)[0] for p, _ in filtered if "/" in p}
        common_pref = (
            next(iter(first_segs)) + "/"
            if filtered and all("/" in p for p, _ in filtered) and len(first_segs) == 1
            else ""
        )

        files_map: Dict[str, bytes] = {}
        path_lookup: Dict[str, str] = {}
        for p, d in filtered:
            rel = p[len(common_pref) :] if common_pref and p.startswith(common_pref) else p
            if not rel:
                continue
            files_map[rel] = d
            path_lookup[rel.lower()] = rel

        meta_title: Optional[str] = None
        meta_mode: Optional[str] = None
        meta_map: Dict[str, Dict[str, Any]] = {}
        if META_SIDECAR_NAME in path_lookup:
            try:
                parsed = json.loads(files_map[path_lookup[META_SIDECAR_NAME]].decode("utf-8"))
                meta_title = parsed.get("project_title")
                meta_mode = parsed.get("mode")
                for n in parsed.get("nodes") or []:
                    np = str(n.get("path") or "").lower()
                    if np:
                        meta_map[np] = n
            except (ValueError, UnicodeDecodeError) as exc:
                log_suppressed(_logger, "Malformed .scriv_metadata.json ignored", exc)

        main_path = path_lookup.get("main.tex")
        if not main_path:
            for k in sorted(files_map.keys()):
                if k.lower().endswith(".tex"):
                    txt = files_map[k].decode("utf-8", errors="replace")
                    if r"\documentclass" in txt and r"\begin{document}" in txt:
                        main_path = k
                        break
        if not main_path:
            raise FileNotFoundError("No main.tex with \\documentclass found in Overleaf source.")

        main_tex = files_map[main_path].decode("utf-8", errors="replace")
        resolved_mode = (
            mode_norm
            if mode_norm != "auto"
            else (
                meta_mode
                if meta_mode in ("academic", "fiction")
                else ("fiction" if r"\scenebreak" in main_tex else "academic")
            )
        )
        m_title = re.search(r"\\title\s*\{([^{}]+)\}", main_tex)
        proj_title = (
            (title or "").strip()
            or meta_title
            or (m_title.group(1).strip() if m_title else Path(abs_in).stem or "Manuscript")
        )

        uuid_counter = 0

        def next_uuid() -> str:
            nonlocal uuid_counter
            uuid_counter += 1
            return f"{uuid_counter:08X}-5C12-4000-8000-{uuid_counter:012X}"

        def resolve_tex(raw_target: str, base_dir: str) -> Optional[str]:
            cl = _strip_dot_slash(raw_target.strip())
            cands = []
            if base_dir:
                cands.extend([f"{base_dir}/{cl}", f"{base_dir}/{cl}.tex"])
            cands.extend([cl, f"{cl}.tex"])
            for c in cands:
                hit = path_lookup.get(c.lower())
                if hit:
                    return hit
            return None

        visited: Set[str] = {main_path.lower()}
        scenes_count = 0
        excluded_count = 0

        def build_node(rel_path: str, default_type: str, include_in_compile: bool) -> ScrivTreeNode:
            nonlocal scenes_count, excluded_count
            visited.add(rel_path.lower())
            tex = files_map.get(rel_path, b"").decode("utf-8", errors="replace")
            st = meta_map.get(rel_path.lower()) or {}

            m_uid = re.search(r"^%\s*@scriv-uuid:\s*(.+)$", tex, flags=re.M)
            uid = str(st.get("uuid") or (m_uid.group(1).strip() if m_uid else "") or next_uuid())

            m_sc = re.search(r"^%\s*@scriv-(?:scene|title):\s*(.+)$", tex, flags=re.M)
            m_cmd = re.search(r"\\(?:chapter\*?|section|subsection)\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}", tex)
            node_title = (
                str(st.get("title") or "").strip()
                or (m_sc.group(1).strip() if m_sc else "")
                or (m_cmd.group(1).strip() if m_cmd else "")
                or Path(rel_path).stem.replace("_", " ")
            )

            base_dir = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
            children: List[ScrivTreeNode] = []
            for ln in tex.splitlines():
                t = ln.strip()
                is_excl = False
                m_ref = None
                if t.startswith(r"% \input{"):
                    is_excl = True
                    m_ref = re.search(r"\\input\{([^{}]+)\}", t)
                elif not t.startswith("%"):
                    m_ref = re.search(r"\\(?:input|include)\{([^{}]+)\}", t)
                if m_ref:
                    child_rel = resolve_tex(m_ref.group(1), base_dir)
                    if (
                        child_rel
                        and child_rel.lower() not in visited
                        and not _is_latex_build_path(child_rel)
                        and not _is_table_asset(child_rel)
                    ):
                        child = build_node(child_rel, "Text", not is_excl)
                        if not child.include_in_compile:
                            excluded_count += 1
                        else:
                            scenes_count += 1
                        children.append(child)

            itype = "Folder" if children else str(st.get("type") or default_type)
            eff_inc = bool(st["include_in_compile"]) if "include_in_compile" in st else include_in_compile
            return ScrivTreeNode(
                uuid=uid,
                item_type=itype,
                title=node_title,
                include_in_compile=eff_inc,
                synopsis=str(st.get("synopsis") or ""),
                notes=str(st.get("notes") or ""),
                label=str(st.get("label") or ""),
                status=str(st.get("status") or ""),
                target_words=int(st.get("target_words") or 0),
                markdown=_latex_body_to_md(tex),
                children=children,
            )

        body = main_tex.split(r"\begin{document}", 1)[-1].split(r"\end{document}", 1)[0]
        main_dir = main_path.rsplit("/", 1)[0] if "/" in main_path else ""
        zone = "main"
        tree = ScrivProjectTree(title=proj_title)
        fm_nodes: List[ScrivTreeNode] = []
        app_nodes: List[ScrivTreeNode] = []
        chapters_count = 0

        for ln in body.splitlines():
            t = ln.strip()
            if t.startswith(r"\frontmatter"):
                zone = "front"
                continue
            if t.startswith(r"\mainmatter"):
                zone = "main"
                continue
            if t.startswith(r"\appendix"):
                zone = "appendix"
                continue
            if t.startswith(r"\backmatter"):
                zone = "back"
                continue

            is_excl = False
            m_ref = None
            if t.startswith(r"% \input{"):
                is_excl = True
                m_ref = re.search(r"\\input\{([^{}]+)\}", t)
            elif not t.startswith("%"):
                m_ref = re.search(r"\\(?:include|input)\{([^{}]+)\}", t)
            if m_ref:
                rel = resolve_tex(m_ref.group(1), main_dir)
                if not rel or rel.lower() in visited or _is_latex_build_path(rel):
                    continue
                node = build_node(rel, "Text", not is_excl)
                if not node.include_in_compile:
                    excluded_count += 1
                    tree.draft.append(node)
                elif zone == "front" or rel.lower().startswith("frontmatter/"):
                    fm_nodes.append(node)
                elif zone == "appendix" or rel.lower().startswith("appendices/"):
                    app_nodes.append(node)
                else:
                    chapters_count += 1
                    tree.draft.append(node)

        if fm_nodes:
            tree.draft.insert(
                0,
                ScrivTreeNode(
                    uuid=next_uuid(),
                    item_type="Folder",
                    title="Front Matter",
                    include_in_compile=True,
                    label="Front Matter",
                    children=fm_nodes,
                ),
            )
        if app_nodes:
            tree.draft.append(
                ScrivTreeNode(
                    uuid=next_uuid(),
                    item_type="Folder",
                    title="Appendices",
                    include_in_compile=True,
                    label="Appendix",
                    children=app_nodes,
                ),
            )

        latex_build_nodes: List[ScrivTreeNode] = []
        res_note_nodes: List[ScrivTreeNode] = []
        for rel in sorted(files_map.keys()):
            low = rel.lower()
            if low == META_SIDECAR_NAME:
                continue
            data = files_map[rel]
            if rel == main_path or _is_latex_build_path(rel):
                tree.latex_build_files.append((rel, data))
                latex_build_nodes.append(
                    ScrivTreeNode(
                        uuid=next_uuid(),
                        item_type="Text",
                        title=rel,
                        include_in_compile=False,
                        synopsis="Preserved Overleaf LaTeX build file",
                        label="LaTeX-Build",
                        markdown=data.decode("utf-8", errors="replace"),
                    )
                )
            elif _is_figure_asset(rel) or _is_table_asset(rel) or _is_bib_asset(rel):
                tree.research_binary_files.append((rel, data))
            elif low.startswith("research/") and low.endswith((".md", ".txt")):
                st = meta_map.get(low) or {}
                res_note_nodes.append(
                    ScrivTreeNode(
                        uuid=str(st.get("uuid") or next_uuid()),
                        item_type="Text",
                        title=str(st.get("title") or Path(rel).stem),
                        include_in_compile=False,
                        synopsis=str(st.get("synopsis") or ""),
                        notes=str(st.get("notes") or ""),
                        label=str(st.get("label") or "Note"),
                        markdown=data.decode("utf-8", errors="replace").strip(),
                    )
                )

        if latex_build_nodes:
            tree.research.append(
                ScrivTreeNode(
                    uuid=next_uuid(),
                    item_type="Folder",
                    title="LaTeX-Build",
                    include_in_compile=False,
                    synopsis="Overleaf preamble, main.tex, and class/style files (isolated from Draft)",
                    label="LaTeX-Build",
                    children=latex_build_nodes,
                )
            )
        tree.research.extend(res_note_nodes)

        written = export_scriv_project_tree(tree, out_scriv_dir)
        return {
            "direction": "overleaf_to_scriv",
            "mode": resolved_mode,
            "project_title": proj_title,
            "output": os.path.abspath(os.fspath(out_scriv_dir)),
            "chapters": chapters_count,
            "scenes": scenes_count,
            "frontmatter_items": len(fm_nodes),
            "appendix_items": len(app_nodes),
            "research_assets": len(tree.research_binary_files),
            "latex_build_files": len(tree.latex_build_files),
            "excluded_items": excluded_count,
            "metadata_preserved": bool(meta_map),
            "files_written": written,
        }
