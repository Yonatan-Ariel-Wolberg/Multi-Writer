r"""
Multi-Writer — CodexPage: Native ISO/IEC 29500 `.docx` Builder (DocxBuilder)
==============================================================================
Module:       multiwriter.docx_engine.builder
Layer:        Dual-Engine Compiler — CodexPage OOXML Builder
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`hashlib`, `os`, `re`, `subprocess`, `tempfile`);
              `python-docx`, Pillow, optional local Ghostscript (`gs`),
              `multiwriter.{docx_engine,parser}.*`,
              `multi_writer.utils.syntax_highlighter`

Purpose:
    Synthesizes publication-ready ISO/IEC 29500 `.docx` manuscripts from
    parsed TeXAtelier LaTeX ASTs: native heading outlines, clickable
    bookmarks/cross-references, Tabularium Booktabs tables with auto-landscape
    rotation, 300-DPI vector figures & TikZ diagrams, native `<m:oMathPara>` /
    `<m:eqArr>` OMML display equations, syntax-highlighted code frames,
    native TOC/LOF/LOT fields, and Harvard-sorted BiblioDesk bibliographies.

Security & Rootless Invariants:
    - Enforces `<w:widowControl/>`, `<w:keepNext/>`, `<w:cantSplit/>`, and
      `<w:updateFields w:val="true"/>`; runs optional `gs` strictly with
      `-dSAFER`/`shell=False` and content-addressed SHA-256 temp caching.

Key Exports:
    - `DocxBuilder`
"""

import hashlib
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from PIL import Image

from multiwriter.docx_engine.styles import (
    add_bookmarks_to_paragraph,
    append_styled_run_or_hyperlink,
    sanitize_bookmark_name,
    setup_document_styles,
)
from multiwriter.docx_engine.page_layout import (
    apply_layout_margins_and_size,
    enable_update_fields_on_open,
    setup_page_geometry,
    setup_section_header_footer,
    start_landscape_section,
    end_landscape_section,
)
from multiwriter.docx_engine.table_formatter import (
    _insert_tblpr_child,
    append_seq_caption_prefix,
    format_docx_table,
)
from multiwriter.parser.latex_ast import _strip_xml_illegal_chars
from multiwriter.docx_engine.omml_converter import (
    extract_equation_tag,
    latex_equation_to_omml_paras,
    latex_subequations_to_omml_rows,
)
from multiwriter.docx_engine.svg_vector import (
    embed_svg_blip_in_docx_run,
    rasterize_svg_to_png,
)

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
    _logger = get_logger("multiwriter.docx_engine.builder")
except Exception:
    _logger = logging.getLogger("multiwriter.docx_engine.builder")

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
    bibliography_sort_key,
    extract_balanced_arg,
    format_bibliography_entry,
)
from multiwriter.parser.latex_ast import (
    TikzBlock,
    clean_plain_text,
    extract_latex_caption,
    extract_latex_short_caption,
    extract_subfigures,
    parse_latex_table_block_rich,
    parse_latex_to_runs,
)
from multiwriter.parser.tikz_renderer import render_tikz_block

_FALLBACK_LIGHT_PALETTE = {"plain": ("0F172A", False, False)}


def _resolve_syntax_highlighter():
    """Lazily resolve optional syntax highlighting without creating a top-level circular dependency."""
    try:
        import importlib
        mod = importlib.import_module("multi_writer.utils.syntax_highlighter")
        return (
            mod.LIGHT_PALETTE,
            mod.format_language_badge,
            mod.normalize_language,
            mod.tokenize_code,
        )
    except Exception:
        return (
            _FALLBACK_LIGHT_PALETTE,
            lambda lang: (str(lang or "text").strip().upper() or "TEXT"),
            lambda lang: (str(lang or "plain").strip().lower() or "plain"),
            lambda raw, _lang: [("plain", raw)],
        )


def _discover_pdf_rasterizer() -> Tuple[Optional[str], Optional[str]]:
    """Locate an available PDF-to-PNG rasterizer (`gs`, `gswin64c`, `gswin32c`, or `pdftoppm`)."""
    path_env = os.environ.get("PATH", "")
    if not path_env:
        return None, None
    for cand in ("gs", "gswin64c", "gswin32c", "pdftoppm"):
        found = shutil.which(cand, path=path_env)
        if found:
            return cand, found
    return None, None


def _render_pdf_page_to_png(pdf_path: str, cache_dir: str, page: int = 1, dpi: int = 300) -> Optional[str]:
    """Render a single PDF page to a crisp lossless PNG using Ghostscript (`gs`/`gswin64c`/`gswin32c`) or `pdftoppm`."""
    if not os.path.isfile(pdf_path):
        return None
    os.makedirs(cache_dir, exist_ok=True)
    # Content-addressable cache key includes mtime so regenerated PDF figures invalidate stale PNGs
    key = hashlib.sha256(f"{os.path.abspath(pdf_path)}|{page}|{dpi}|{os.path.getmtime(pdf_path)}".encode()).hexdigest()[:16]
    out_png = os.path.join(cache_dir, f"fig_{key}_p{page}.png")
    if os.path.isfile(out_png) and os.path.getsize(out_png) > 512:
        return out_png

    rast_name, rast_bin = _discover_pdf_rasterizer()
    if not rast_name or not rast_bin:
        return None

    try:
        if rast_name == "pdftoppm":
            prefix = os.path.splitext(out_png)[0]
            cmd = [
                rast_bin,
                "-png",
                "-r",
                str(dpi),
                "-singlefile",
                "-f",
                str(page),
                "-l",
                str(page),
                pdf_path,
                prefix,
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            expected = prefix + ".png"
            if res.returncode == 0 and os.path.isfile(expected) and os.path.getsize(expected) > 100:
                if os.path.abspath(expected) != os.path.abspath(out_png):
                    shutil.copy2(expected, out_png)
                return out_png
            return None

        cmd = [
            rast_bin,
            "-dSAFER",
            "-dBATCH",
            "-dNOPAUSE",
            "-sDEVICE=png16m",
            f"-r{dpi}",
            "-dTextAlphaBits=4",
            "-dGraphicsAlphaBits=4",
            f"-dFirstPage={page}",
            f"-dLastPage={page}",
            f"-sOutputFile={out_png}",
            pdf_path,
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        if res.returncode == 0 and os.path.isfile(out_png) and os.path.getsize(out_png) > 100:
            return out_png
    except Exception as exc:
        log_suppressed(_logger, f"PDF figure rasterization via {rast_name} failed for {pdf_path!r}", exc)
        return None
    return None


def _discover_pdf_svg_converter() -> Tuple[Optional[str], Optional[str]]:
    """Locate an optional PDF-to-SVG vector converter (`pdftocairo`, `pdf2svg`, or `mutool`)."""
    path_env = os.environ.get("PATH", "")
    if not path_env:
        return None, None
    for cand in ("pdftocairo", "pdf2svg", "mutool"):
        found = shutil.which(cand, path=path_env)
        if found:
            return cand, found
    return None, None


def _render_pdf_page_to_svg(pdf_path: str, cache_dir: str, page: int = 1) -> Optional[str]:
    """Convert a single PDF page to a native SVG file when `pdftocairo`, `pdf2svg`, or `mutool` is installed."""
    if not os.path.isfile(pdf_path):
        return None
    conv_name, conv_bin = _discover_pdf_svg_converter()
    if not conv_name or not conv_bin:
        return None
    os.makedirs(cache_dir, exist_ok=True)
    key = hashlib.sha256(f"{os.path.abspath(pdf_path)}|{page}|svg|{os.path.getmtime(pdf_path)}".encode()).hexdigest()[:16]
    out_svg = os.path.join(cache_dir, f"fig_{key}_p{page}.svg")
    if os.path.isfile(out_svg) and os.path.getsize(out_svg) > 64:
        return out_svg
    try:
        if conv_name == "pdftocairo":
            cmd = [conv_bin, "-svg", "-f", str(page), "-l", str(page), pdf_path, out_svg]
        elif conv_name == "pdf2svg":
            cmd = [conv_bin, pdf_path, out_svg, str(page)]
        else:  # mutool
            cmd = [conv_bin, "draw", "-F", "svg", "-o", out_svg, pdf_path, str(page)]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        if res.returncode == 0 and os.path.isfile(out_svg) and os.path.getsize(out_svg) > 64:
            return out_svg
    except Exception as exc:
        log_suppressed(_logger, f"PDF-to-SVG vector conversion via {conv_name} failed for {pdf_path!r}", exc)
    return None


# OOXML complex field helpers: begin (w:dirty="true") -> instrText -> separate -> cached text -> end
def _append_fld_char(paragraph, fld_type: str, dirty: bool = False) -> None:
    r_el = OxmlElement("w:r")
    fc = OxmlElement("w:fldChar")
    fc.set(qn("w:fldCharType"), fld_type)
    if dirty:
        fc.set(qn("w:dirty"), "true")
    r_el.append(fc)
    paragraph._p.append(r_el)


def _append_instr_text(paragraph, instr: str) -> None:
    r_el = OxmlElement("w:r")
    it = OxmlElement("w:instrText")
    it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    it.text = f" {_strip_xml_illegal_chars(instr)} "
    r_el.append(it)
    paragraph._p.append(r_el)


def _append_tc_field(paragraph, entry_text: str, list_id: str, level: int = 1) -> None:
    """Append a hidden native Word `TC` field (`TC "<text>" \\f <id> \\l <lvl>`) for short LOF/LOT refresh."""
    clean_entry = re.sub(r"\s+", " ", _strip_xml_illegal_chars(entry_text or "")).strip()
    if not clean_entry:
        return
    escaped = clean_entry.replace("\\", "\\\\").replace('"', '\\"')
    instr = f'TC "{escaped}" \\f {_strip_xml_illegal_chars(list_id)} \\l {max(1, int(level))}'

    def _vanished_run() -> Any:
        r_el = OxmlElement("w:r")
        rPr = OxmlElement("w:rPr")
        rPr.append(OxmlElement("w:vanish"))
        r_el.append(rPr)
        return r_el

    r_beg = _vanished_run()
    fc_beg = OxmlElement("w:fldChar")
    fc_beg.set(qn("w:fldCharType"), "begin")
    r_beg.append(fc_beg)
    paragraph._p.append(r_beg)

    r_ins = _vanished_run()
    it = OxmlElement("w:instrText")
    it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    it.text = f" {instr} "
    r_ins.append(it)
    paragraph._p.append(r_ins)

    r_end = _vanished_run()
    fc_end = OxmlElement("w:fldChar")
    fc_end.set(qn("w:fldCharType"), "end")
    r_end.append(fc_end)
    paragraph._p.append(r_end)


_PAGENUM_FMT_TO_OOXML: Dict[str, Optional[str]] = {
    "roman": "lowerRoman",
    "Roman": "upperRoman",
    "arabic": "decimal",
    "alph": "lowerLetter",
    "Alph": "upperLetter",
    "none": None,
    "gobble": None,
}

_SECTPR_AFTER_PGNUMTYPE = frozenset({
    qn("w:cols"),
    qn("w:formProt"),
    qn("w:vAlign"),
    qn("w:noEndnote"),
    qn("w:titlePg"),
    qn("w:textDirection"),
    qn("w:bidi"),
    qn("w:rtlGutter"),
    qn("w:docGrid"),
    qn("w:printerSettings"),
    qn("w:sectPrChange"),
})


def _set_section_pg_num_type(sec, fmt: Optional[str], start: Optional[int]) -> None:
    """Write ISO/IEC 29500 `<w:pgNumType w:fmt="..." w:start="..."/>` in valid `<w:sectPr>` schema order."""
    sectPr = sec._sectPr
    for old in list(sectPr.findall(qn("w:pgNumType"))):
        sectPr.remove(old)

    ooxml_fmt = _PAGENUM_FMT_TO_OOXML.get(fmt) if fmt is not None else None
    if ooxml_fmt is None and start is None:
        return

    pg_num = OxmlElement("w:pgNumType")
    if ooxml_fmt is not None:
        pg_num.set(qn("w:fmt"), ooxml_fmt)
    if start is not None:
        try:
            start_int = max(0, int(start))
            pg_num.set(qn("w:start"), str(start_int))
        except (TypeError, ValueError) as exc:
            log_suppressed(_logger, f"Ignored invalid page numbering start value {start!r}", exc)

    children = list(sectPr)
    insert_idx = len(children)
    for idx, child in enumerate(children):
        if child.tag in _SECTPR_AFTER_PGNUMTYPE:
            insert_idx = idx
            break
    sectPr.insert(insert_idx, pg_num)


def _clear_header_or_footer_story(story) -> None:
    """Clear all runs/fields from a header or footer story while keeping one clean empty paragraph."""
    for p in list(story.paragraphs):
        p_el = p._p
        for child in list(p_el):
            if child.tag != qn("w:pPr"):
                p_el.remove(child)


def _configure_section_footer_for_numbering(
    sec,
    title: str,
    fmt: Optional[str],
    *,
    suppress_first_page: bool = False,
) -> None:
    """Configure unlinked section header/footer and `<w:titlePg/>` according to page-numbering mode."""
    sec.header.is_linked_to_previous = False
    sec.footer.is_linked_to_previous = False

    if suppress_first_page:
        sec.different_first_page_header_footer = True
        sec.first_page_header.is_linked_to_previous = False
        sec.first_page_footer.is_linked_to_previous = False
        _clear_header_or_footer_story(sec.first_page_header)
        _clear_header_or_footer_story(sec.first_page_footer)
    else:
        sec.different_first_page_header_footer = False
        for old_tp in list(sec._sectPr.findall(qn("w:titlePg"))):
            sec._sectPr.remove(old_tp)

    # Always write crisp running header on default pages
    hdr_p = sec.header.paragraphs[0] if sec.header.paragraphs else sec.header.add_paragraph()
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    for child in list(hdr_p._p):
        if child.tag != qn("w:pPr"):
            hdr_p._p.remove(child)
    safe_hdr_title = _strip_xml_illegal_chars(title)
    if safe_hdr_title:
        r_hdr = hdr_p.add_run(safe_hdr_title)
        r_hdr.font.name = "Calibri"
        r_hdr.font.size = Pt(8.5)
        r_hdr.font.color.rgb = RGBColor(148, 163, 184)

    # Footer: omit page field when fmt is none/gobble; emit dynamic PAGE field otherwise
    ftr_p = sec.footer.paragraphs[0] if sec.footer.paragraphs else sec.footer.add_paragraph()
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for child in list(ftr_p._p):
        if child.tag != qn("w:pPr"):
            ftr_p._p.remove(child)

    if fmt in ("none", "gobble"):
        return

    fld_page = parse_xml(
        f'<w:fldSimple {nsdecls("w")} w:instr="PAGE">'
        '<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
        '<w:sz w:val="18"/><w:color w:val="64748B"/></w:rPr><w:t></w:t></w:r>'
        "</w:fldSimple>"
    )
    ftr_p._p.append(fld_page)


class DocxBuilder:
    """Master OpenXML Document Builder for academic dissertations and papers."""

    def __init__(
        self,
        title: str = "Academic Dissertation",
        project_root: Optional[str] = None,
        graphics_extensions: Optional[List[str]] = None,
        graphics_paths: Optional[List[str]] = None,
        render_dpi: int = 300,
        layout: Optional[Dict[str, Any]] = None,
        tikz_preamble_extras: str = "",
    ):
        self.title = _strip_xml_illegal_chars(title)
        self.project_root = os.path.abspath(project_root) if project_root else os.getcwd()
        self.graphics_extensions = graphics_extensions or [".pdf", ".png", ".jpg", ".jpeg", ".svg"]
        self.graphics_paths = list(graphics_paths or [])
        self.render_dpi = render_dpi
        self.layout: Dict[str, Any] = dict(layout) if layout else {}
        self.tikz_preamble_extras: str = tikz_preamble_extras or ""
        try:
            _bfs = float(self.layout.get("base_font_size_pt", 11.0))
            if not math.isfinite(_bfs):
                _bfs = 11.0
        except (TypeError, ValueError):
            _bfs = 11.0
        try:
            _ls = float(self.layout.get("line_spacing", 1.35))
            if not math.isfinite(_ls):
                _ls = 1.35
        except (TypeError, ValueError):
            _ls = 1.35
        self.body_font_size_pt: float = max(8.0, min(18.0, _bfs))
        self.line_spacing: float = max(1.0, min(3.0, _ls))
        self.chapter_page_break: bool = bool(self.layout.get("chapter_page_break", False))
        self.doc = Document()
        self.is_landscape = bool(self.layout.get("orientation") == "landscape")
        self.images: List[str] = []
        self._svg_sibling_map: Dict[str, str] = {}
        self.equations_rendered: int = 0
        self.omml_equations_rendered: int = 0
        self.tikz_rendered: int = 0
        self._has_body_content: bool = False
        self._seen_heading: bool = False
        self._at_fresh_page: bool = True
        self._current_page_num_fmt: Optional[str] = None
        self._bookmark_state: Dict[str, Any] = {"next_id": 1, "seen": set()}
        self._cache_tmp = tempfile.TemporaryDirectory(prefix="multiwriter_figs_")
        try:
            self._init_layout()
        except Exception:
            self.cleanup()
            raise

    def __enter__(self) -> "DocxBuilder":
        return self

    def __exit__(self, _exc_type, _exc_val, _exc_tb) -> None:
        self.cleanup()

    def _init_layout(self) -> None:
        setup_document_styles(self.doc)
        # Synchronize Normal body style with extracted LaTeX font size & line spacing
        normal = self.doc.styles["Normal"]
        normal.font.size = Pt(self.body_font_size_pt)
        normal.paragraph_format.line_spacing = self.line_spacing
        normal.paragraph_format.widow_control = True

        # Keep Caption and EquationText styles cleanly widow-controlled
        if "Caption" in self.doc.styles:
            self.doc.styles["Caption"].paragraph_format.widow_control = True
        if "EquationText" in self.doc.styles:
            self.doc.styles["EquationText"].paragraph_format.widow_control = True

        setup_page_geometry(self.doc, self.title, layout=self.layout or None)
        # Always inject <w:updateFields w:val="true"/> in word/settings.xml so Word refreshes TOC/LOF/LOT/pages on open
        enable_update_fields_on_open(self.doc)

    def _available_content_width_in(self) -> float:
        """Compute exact usable text width in inches from the active Word section geometry."""
        try:
            sec = self.doc.sections[-1]
            avail = sec.page_width.inches - sec.left_margin.inches - sec.right_margin.inches
            if 3.0 <= avail <= 12.0:
                return avail
        except Exception as exc:
            log_suppressed(_logger, "Failed reading active section geometry width; using default", exc)
        return 9.0 if self.is_landscape else 6.2

    def _available_content_width_dxa(self) -> int:
        """Compute exact printable page width in OOXML twips (DXA; 1 inch = 1440 DXA)."""
        return max(4320, int(round(self._available_content_width_in() * 1440.0)))

    def _ensure_explicit_normal_style(self, paragraph, style_name: str = "Normal") -> None:
        """Ensure `<w:pStyle w:val="Normal"/>` is serialized explicitly on Normal body paragraphs."""
        if style_name != "Normal":
            return
        pPr = paragraph._p.get_or_add_pPr()
        if pPr.find(qn("w:pStyle")) is None:
            pStyle = OxmlElement("w:pStyle")
            pStyle.set(qn("w:val"), "Normal")
            pPr.insert(0, pStyle)

    def _ensure_inter_table_separator(self) -> None:
        """Insert a compact Normal separator ONLY when two `<w:tbl>` elements would directly touch."""
        body = self.doc.element.body
        non_sect = [el for el in body if el.tag != qn("w:sectPr")]
        if non_sect and non_sect[-1].tag == qn("w:tbl"):
            p_sep = self.doc.add_paragraph(style="Normal")
            self._ensure_explicit_normal_style(p_sep, "Normal")
            p_sep.paragraph_format.space_before = Pt(0)
            p_sep.paragraph_format.space_after = Pt(4)
            p_sep.paragraph_format.line_spacing = 1.0
            pPr = p_sep._p.get_or_add_pPr()
            if pPr.find(qn("w:widowControl")) is None:
                pPr.append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))

    def _set_table_explicit_dxa_widths(self, tbl, col_dxas: List[int]) -> None:
        """Write explicit positive DXA `<w:tblW>`, `<w:tblLayout w:type="fixed"/>`, `<w:tblGrid>`, and `<w:tcW>`."""
        if not col_dxas:
            return
        total_dxa = max(1440, int(sum(col_dxas)))
        tbl_el = tbl._tbl
        tblPr = tbl_el.tblPr

        # Replace or insert <w:tblW w:w="<dxa>" w:type="dxa"/> and <w:tblLayout w:type="fixed"/> in CT_TblPr order
        tblW = OxmlElement("w:tblW")
        tblW.set(qn("w:w"), str(total_dxa))
        tblW.set(qn("w:type"), "dxa")
        _insert_tblpr_child(tblPr, tblW)

        tblLayout = OxmlElement("w:tblLayout")
        tblLayout.set(qn("w:type"), "fixed")
        _insert_tblpr_child(tblPr, tblLayout)

        # Rebuild <w:tblGrid> with exact <w:gridCol w:w="..."/> entries
        tblGrid = tbl_el.find(qn("w:tblGrid"))
        if tblGrid is None:
            tblGrid = OxmlElement("w:tblGrid")
            tbl_el.insert(list(tbl_el).index(tblPr) + 1, tblGrid)
        for old_gc in list(tblGrid.findall(qn("w:gridCol"))):
            tblGrid.remove(old_gc)
        for cw in col_dxas:
            gc = OxmlElement("w:gridCol")
            gc.set(qn("w:w"), str(max(240, int(cw))))
            tblGrid.append(gc)

        # Sync explicit <w:tcW w:w="..." w:type="dxa"/> on every <w:tc> respecting <w:gridSpan>
        ncols = len(col_dxas)
        for tr in tbl_el.findall(qn("w:tr")):
            c_idx = 0
            for tc in tr.findall(qn("w:tc")):
                tcPr = tc.find(qn("w:tcPr"))
                if tcPr is None:
                    tcPr = OxmlElement("w:tcPr")
                    tc.insert(0, tcPr)
                gs_el = tcPr.find(qn("w:gridSpan"))
                span = 1
                if gs_el is not None:
                    try:
                        span = max(1, int(gs_el.get(qn("w:val"), "1")))
                    except ValueError as exc:
                        log_suppressed(_logger, "Failed parsing table cell gridSpan", exc)
                end_c = min(ncols, c_idx + span)
                cell_dxa = sum(col_dxas[c_idx:end_c]) if c_idx < ncols else col_dxas[-1]
                for old_tcw in list(tcPr.findall(qn("w:tcW"))):
                    tcPr.remove(old_tcw)
                tcW = OxmlElement("w:tcW")
                tcW.set(qn("w:w"), str(max(240, int(cell_dxa))))
                tcW.set(qn("w:type"), "dxa")
                tcPr.insert(0, tcW)
                c_idx += span

    def _polish_publication_table(
        self,
        tbl,
        target_cols: int,
        rows: List[Any],
        header_row_count: Optional[int] = None,
        has_footnotes: bool = False,
        diag_cells: Optional[Dict[Tuple[int, int], Dict[str, str]]] = None,
    ) -> None:
        """Upgrade a rendered data table to publication-grade DXA fixed widths, booktabs rules, and panel styling."""
        # 1. Prune redundant empty TableNote spacer paragraph emitted by format_docx_table when no footnotes exist
        if not has_footnotes:
            body = self.doc.element.body
            non_sect = [el for el in body if el.tag != qn("w:sectPr")]
            if non_sect and non_sect[-1].tag == qn("w:p"):
                last_p = non_sect[-1]
                pPr = last_p.find(qn("w:pPr"))
                pStyle = pPr.find(qn("w:pStyle")) if pPr is not None else None
                txt = "".join(t.text or "" for t in last_p.iter(qn("w:t"))).strip()
                has_special = (
                    last_p.find(f".//{qn('w:drawing')}") is not None
                    or last_p.find(f".//{qn('w:bookmarkStart')}") is not None
                    or last_p.find(f".//{qn('w:br')}") is not None
                    or (pPr is not None and pPr.find(qn("w:sectPr")) is not None)
                )
                if not txt and not has_special and pStyle is not None and pStyle.get(qn("w:val")) == "TableNote":
                    body.remove(last_p)

        ncols = max(1, int(target_cols))
        avail_dxa = self._available_content_width_dxa()
        tbl_el = tbl._tbl
        tr_els = tbl_el.findall(qn("w:tr"))
        if not tr_els:
            return

        # 2. Compute content-weighted column widths with sensible min/max bounds so no column wraps single characters
        col_text_lens = [4] * ncols
        col_max_word = [3] * ncols
        for tr in tr_els:
            c_idx = 0
            for tc in tr.findall(qn("w:tc")):
                tcPr = tc.find(qn("w:tcPr"))
                gs_el = tcPr.find(qn("w:gridSpan")) if tcPr is not None else None
                span = 1
                if gs_el is not None:
                    try:
                        span = max(1, int(gs_el.get(qn("w:val"), "1")))
                    except ValueError as exc:
                        log_suppressed(_logger, "Failed parsing gridSpan during width calculation", exc)
                if span == 1 and c_idx < ncols:
                    cell_txt = " ".join(t.text or "" for t in tc.iter(qn("w:t"))).strip()
                    if cell_txt:
                        col_text_lens[c_idx] = max(col_text_lens[c_idx], min(len(cell_txt), 44))
                        longest_tok = max((len(tok) for tok in cell_txt.split()), default=3)
                        col_max_word[c_idx] = max(col_max_word[c_idx], min(longest_tok, 16))
                c_idx += span

        weights = [max(float(tl), float(mw) * 1.4, 5.0) for tl, mw in zip(col_text_lens, col_max_word)]
        total_w = max(sum(weights), 1.0)
        # Sensible min/max column bounds scaled to table width
        min_col_dxa = max(560, int(avail_dxa / max(ncols * 2.1, 2.5)))
        max_col_dxa = int(avail_dxa * (0.42 if ncols >= 4 else 0.65))
        raw_dxas = [
            max(min_col_dxa, min(max_col_dxa, int(round((w / total_w) * avail_dxa))))
            for w in weights
        ]
        # Rescale proportionally so sum(col_dxas) == avail_dxa exactly even for very wide tables
        min_floor = min(480, max(180, avail_dxa // max(1, ncols)))
        scale = avail_dxa / float(max(sum(raw_dxas), 1))
        col_dxas = [max(min_floor, int(round(d * scale))) for d in raw_dxas]
        diff = avail_dxa - sum(col_dxas)
        if col_dxas and diff != 0:
            widest_i = max(range(ncols), key=lambda idx: col_dxas[idx])
            col_dxas[widest_i] = max(min_floor, col_dxas[widest_i] + diff)

        self._set_table_explicit_dxa_widths(tbl, col_dxas)

        # 3. Booktabs rules (1.5pt top/bottom #003366, 0.75pt midrule after header, zero vertical lines)
        tblPr = tbl_el.tblPr
        _insert_tblpr_child(
            tblPr,
            parse_xml(
                f'<w:tblBorders {nsdecls("w")}>'
                f'<w:top w:val="single" w:sz="12" w:space="0" w:color="003366"/>'
                f'<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
                f'<w:bottom w:val="single" w:sz="12" w:space="0" w:color="003366"/>'
                f'<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
                f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
                f'<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
                f"</w:tblBorders>"
            ),
        )
        pad_lr = "75" if ncols >= 8 else "110"
        _insert_tblpr_child(
            tblPr,
            parse_xml(
                f'<w:tblCellMar {nsdecls("w")}>'
                f'<w:top w:w="70" w:type="dxa"/>'
                f'<w:bottom w:w="70" w:type="dxa"/>'
                f'<w:left w:w="{pad_lr}" w:type="dxa"/>'
                f'<w:right w:w="{pad_lr}" w:type="dxa"/>'
                f"</w:tblCellMar>"
            ),
        )

        # 4. Adaptive clean font sizing inside wide tables (9.5pt for <=6 cols, 8.5pt for 7-9, 7.5pt for 10+)
        if ncols >= 10:
            body_sz_half = "15"   # 7.5 pt
            mono_sz_half = "14"   # 7.0 pt
        elif ncols >= 7:
            body_sz_half = "17"   # 8.5 pt
            mono_sz_half = "15"   # 7.5 pt
        else:
            body_sz_half = "19"   # 9.5 pt
            mono_sz_half = "17"   # 8.5 pt

        # Collect diagonal header cell coordinates from both explicit diag_cells and 4-tuple row entries
        eff_diag_cells: Dict[Tuple[int, int], Dict[str, str]] = dict(diag_cells or {})
        for r_i, r_meta in enumerate(rows):
            row_cells_seq = (
                r_meta.get("cells", [])
                if (isinstance(r_meta, dict) and r_meta.get("is_highlighted"))
                else (r_meta if isinstance(r_meta, list) else [])
            )
            c_cur = 0
            for c_item in row_cells_seq:
                cspan_i = int(c_item[1]) if (isinstance(c_item, tuple) and len(c_item) >= 2) else 1
                if isinstance(c_item, tuple) and len(c_item) >= 4 and isinstance(c_item[3], dict):
                    if "diag_row" in c_item[3] or "diag_col" in c_item[3]:
                        eff_diag_cells[(r_i, c_cur)] = c_item[3]
                c_cur += max(1, cspan_i)

        if header_row_count is not None:
            try:
                eff_hdr_rows = max(0, int(header_row_count))
            except (TypeError, ValueError):
                eff_hdr_rows = 1
        else:
            # Preserve multi-row <w:tblHeader/> count emitted by format_docx_table
            existing_hdr_count = 0
            for tr_chk in tr_els:
                trpr_chk = tr_chk.find(qn("w:trPr"))
                if trpr_chk is not None and trpr_chk.find(qn("w:tblHeader")) is not None:
                    existing_hdr_count += 1
                else:
                    break
            eff_hdr_rows = max(1, existing_hdr_count)

        for r_idx, tr in enumerate(tr_els):
            trPr = tr.find(qn("w:trPr"))
            if trPr is None:
                trPr = OxmlElement("w:trPr")
                tr.insert(0, trPr)
            if trPr.find(qn("w:cantSplit")) is None:
                trPr.append(OxmlElement("w:cantSplit"))

            row_meta = rows[r_idx] if r_idx < len(rows) else None
            is_panel_row = isinstance(row_meta, dict) and bool(row_meta.get("is_panel"))
            is_header_row = (r_idx < eff_hdr_rows) and not is_panel_row
            if r_idx < eff_hdr_rows and trPr.find(qn("w:tblHeader")) is None:
                trPr.append(OxmlElement("w:tblHeader"))

            c_col_cursor = 0
            for tc in tr.findall(qn("w:tc")):
                tcPr = tc.find(qn("w:tcPr"))
                if tcPr is None:
                    tcPr = OxmlElement("w:tcPr")
                    tc.insert(0, tcPr)

                gs_el_d = tcPr.find(qn("w:gridSpan"))
                tc_span = 1
                if gs_el_d is not None:
                    try:
                        tc_span = max(1, int(gs_el_d.get(qn("w:val"), "1")))
                    except ValueError as exc:
                        log_suppressed(_logger, "Failed parsing gridSpan in table polish", exc)

                is_diag_cell = (r_idx, c_col_cursor) in eff_diag_cells

                if is_panel_row:
                    # Subtle #EDF2F7 panel banner fill with crisp #003366 bold text
                    for old_shd in list(tcPr.findall(qn("w:shd"))):
                        tcPr.remove(old_shd)
                    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="EDF2F7"/>'))
                    for old_tb in list(tcPr.findall(qn("w:tcBorders"))):
                        tcPr.remove(old_tb)
                    tcPr.append(
                        parse_xml(
                            f'<w:tcBorders {nsdecls("w")}>'
                            f'<w:top w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
                            f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
                            f"</w:tcBorders>"
                        )
                    )
                    for p_el in tc.findall(qn("w:p")):
                        pPr = p_el.find(qn("w:pPr"))
                        if pPr is None:
                            pPr = OxmlElement("w:pPr")
                            p_el.insert(0, pPr)
                        for old_jc in list(pPr.findall(qn("w:jc"))):
                            pPr.remove(old_jc)
                        jc = OxmlElement("w:jc")
                        jc.set(qn("w:val"), "left")
                        pPr.append(jc)
                elif is_header_row:
                    for old_shd in list(tcPr.findall(qn("w:shd"))):
                        tcPr.remove(old_shd)
                    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="003366"/>'))
                    if r_idx == eff_hdr_rows - 1:
                        for old_tb in list(tcPr.findall(qn("w:tcBorders"))):
                            tcPr.remove(old_tb)
                        tcPr.append(
                            parse_xml(
                                f'<w:tcBorders {nsdecls("w")}>'
                                f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="003366"/>'
                                f"</w:tcBorders>"
                            )
                        )

                if is_diag_cell:
                    tc_borders = tcPr.find(qn("w:tcBorders"))
                    if tc_borders is None:
                        tc_borders = OxmlElement("w:tcBorders")
                        tcPr.append(tc_borders)
                    for old_diag in list(tc_borders.findall(qn("w:tl2br"))):
                        tc_borders.remove(old_diag)
                    tc_borders.append(
                        parse_xml(
                            f'<w:tl2br {nsdecls("w")} w:val="single" w:sz="4" w:space="0" w:color="64748B"/>'
                        )
                    )

                for r_el in tc.iter(qn("w:r")):
                    rPr = r_el.find(qn("w:rPr"))
                    if rPr is None:
                        rPr = OxmlElement("w:rPr")
                        r_el.insert(0, rPr)
                    rf = rPr.find(qn("w:rFonts"))
                    is_mono_run = rf is not None and (rf.get(qn("w:ascii")) or "").lower() == "consolas"
                    sz_val = mono_sz_half if is_mono_run else body_sz_half
                    for tag_sz in ("w:sz", "w:szCs"):
                        el_sz = rPr.find(qn(tag_sz))
                        if el_sz is None:
                            el_sz = OxmlElement(tag_sz)
                            rPr.append(el_sz)
                        el_sz.set(qn("w:val"), sz_val)
                    if is_panel_row:
                        if rPr.find(qn("w:b")) is None:
                            rPr.append(OxmlElement("w:b"))
                        col_el = rPr.find(qn("w:color"))
                        if col_el is None:
                            col_el = OxmlElement("w:color")
                            rPr.append(col_el)
                        col_el.set(qn("w:val"), "003366")
                    elif is_header_row:
                        if rPr.find(qn("w:b")) is None:
                            rPr.append(OxmlElement("w:b"))
                        col_el = rPr.find(qn("w:color"))
                        if col_el is None:
                            col_el = OxmlElement("w:color")
                            rPr.append(col_el)
                        col_el.set(qn("w:val"), "FFFFFF")

                c_col_cursor += tc_span

    def cleanup(self) -> None:
        try:
            self._cache_tmp.cleanup()
        except Exception as exc:
            log_suppressed(_logger, "Failed cleaning up temporary figure cache directory", exc)

    def _apply_runs(
        self,
        paragraph,
        runs: List[Dict[str, Any]],
        font_name: str = "Calibri",
        font_size_pt: float = 11.0,
        mono_size_pt: float = 9.5,
        color_rgb: Tuple[int, int, int] = (31, 41, 55),
        inherit_heading: bool = False,
    ) -> None:
        for cr in runs:
            before_len = len(paragraph._p)
            append_styled_run_or_hyperlink(
                paragraph,
                cr,
                font_name=font_name,
                font_size_pt=font_size_pt,
                mono_size_pt=mono_size_pt,
                color_rgb=color_rgb,
                inherit_heading=inherit_heading,
            )
            # Style inline \texttt{...} / \code{...} / \verb|...| runs with subtle pill shading (#F1F5F9);
            # skip hyperlinks, headings, and white-on-dark banner text to preserve visual contrast.
            if (
                cr.get("mono")
                and not cr.get("anchor")
                and not cr.get("url")
                and not inherit_heading
                and color_rgb != (255, 255, 255)
                and len(paragraph._p) > before_len
            ):
                last_el = paragraph._p[-1]
                if last_el.tag == qn("w:r"):
                    rPr = last_el.get_or_add_rPr()
                    if rPr.find(qn("w:shd")) is None:
                        rPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="F1F5F9"/>'))
                    col_el = rPr.find(qn("w:color"))
                    if col_el is not None:
                        col_el.set(qn("w:val"), "1E293B")
                    else:
                        rPr.append(parse_xml(f'<w:color {nsdecls("w")} w:val="1E293B"/>'))

    def add_page_break(self) -> None:
        self.doc.add_page_break()
        self._at_fresh_page = True

    def _strip_trailing_empty_pagebreak_paragraph(self) -> None:
        """Remove a trailing empty page-break-only `<w:p>` before starting a `WD_SECTION.NEW_PAGE` section."""
        body = self.doc.element.body
        non_sect = [el for el in body if el.tag != qn("w:sectPr")]
        if not non_sect or non_sect[-1].tag != qn("w:p"):
            return
        last_p = non_sect[-1]
        pPr = last_p.find(qn("w:pPr"))
        if pPr is not None and pPr.find(qn("w:sectPr")) is not None:
            return
        txt = "".join(t.text or "" for t in last_p.iter(qn("w:t"))).strip()
        has_page_br = any(br.get(qn("w:type")) == "page" for br in last_p.findall(f".//{qn('w:br')}"))
        has_other = (
            last_p.find(f".//{qn('w:drawing')}") is not None
            or last_p.find(f".//{qn('w:bookmarkStart')}") is not None
        )
        if has_page_br and not txt and not has_other:
            body.remove(last_p)

    def apply_page_numbering(
        self,
        fmt: Optional[Any] = None,
        start: Optional[int] = None,
        suppress_first_page: bool = False,
    ) -> None:
        """Configure per-section OOXML `<w:pgNumType>` and `<w:titlePg/>` (accepts kwargs or AST dict)."""
        if isinstance(fmt, dict):
            node = fmt
            fmt = node.get("fmt")
            start = node.get("start")
            suppress_first_page = bool(node.get("suppress_first_page", False))

        # Normalize format token preserving Roman vs roman and Alph vs alph case distinction
        norm_fmt: Optional[str] = None
        if fmt is not None:
            raw_s = str(fmt).strip()
            if raw_s in ("roman", "Roman", "arabic", "alph", "Alph", "none", "gobble"):
                norm_fmt = "none" if raw_s == "gobble" else raw_s
            elif raw_s.lower() == "arabic":
                norm_fmt = "arabic"

        # Case 1: Pure \thispagestyle{empty} suppression on the active section (no section break forced)
        if suppress_first_page and norm_fmt is None and start is None:
            sec = self.doc.sections[-1]
            sec.different_first_page_header_footer = True
            sec.first_page_header.is_linked_to_previous = False
            sec.first_page_footer.is_linked_to_previous = False
            _clear_header_or_footer_story(sec.first_page_header)
            _clear_header_or_footer_story(sec.first_page_footer)
            return

        eff_fmt = norm_fmt if norm_fmt is not None else (self._current_page_num_fmt or "arabic")

        if self._has_body_content:
            self._strip_trailing_empty_pagebreak_paragraph()
            sec = self.doc.add_section(WD_SECTION.NEW_PAGE)
            apply_layout_margins_and_size(sec, layout=self.layout or None, landscape=self.is_landscape)
        else:
            sec = self.doc.sections[-1]

        _set_section_pg_num_type(sec, eff_fmt, start)
        _configure_section_footer_for_numbering(
            sec,
            self.title,
            eff_fmt,
            suppress_first_page=bool(suppress_first_page),
        )
        self._current_page_num_fmt = eff_fmt
        self._at_fresh_page = True

    def set_page_numbering(
        self,
        fmt: Optional[Any] = None,
        start: Optional[int] = None,
        suppress_first_page: bool = False,
    ) -> None:
        """Alias for `apply_page_numbering()`."""
        self.apply_page_numbering(fmt=fmt, start=start, suppress_first_page=suppress_first_page)

    def start_landscape(self) -> None:
        if not self.is_landscape:
            sec = start_landscape_section(self.doc, self.title, layout=self.layout or None)
            if self._current_page_num_fmt is not None:
                _set_section_pg_num_type(sec, self._current_page_num_fmt, None)
                _configure_section_footer_for_numbering(
                    sec, self.title, self._current_page_num_fmt, suppress_first_page=False
                )
            self.is_landscape = True
            self._at_fresh_page = True

    def end_landscape(self) -> None:
        if self.is_landscape:
            sec = end_landscape_section(self.doc, self.title, layout=self.layout or None)
            if self._current_page_num_fmt is not None:
                _set_section_pg_num_type(sec, self._current_page_num_fmt, None)
                _configure_section_footer_for_numbering(
                    sec, self.title, self._current_page_num_fmt, suppress_first_page=False
                )
            self.is_landscape = False
            self._at_fresh_page = True

    def resolve_figure_path(self, rel_img: str, inc_opts: str = "") -> Optional[str]:
        """Resolve a LaTeX `\\includegraphics` path strictly within `self.project_root`."""
        rel_clean = (rel_img or "").strip()
        if not rel_clean:
            return None
        if "\x00" in rel_clean:
            _logger.warning("Blocked figure path containing NUL byte: %r", rel_clean)
            return None

        page_num = 1
        has_explicit_page_opt = False
        pm = re.search(r"page\s*=\s*(\d+)", inc_opts or "")
        if pm:
            page_num = max(1, int(pm.group(1)))
            has_explicit_page_opt = True

        # Strictly contain \graphicspath search bases inside project_root
        search_bases: List[str] = [self.project_root]
        for gp in self.graphics_paths:
            gp_abs = gp if os.path.isabs(gp) else os.path.join(self.project_root, gp)
            if not _is_within_root(gp_abs, self.project_root):
                _logger.warning("Blocked out-of-root \\graphicspath entry: %r", gp)
                continue
            if gp_abs not in search_bases:
                search_bases.append(gp_abs)

        has_pdf_rasterizer = _discover_pdf_rasterizer()[0] is not None
        raster_exts = [".png", ".jpg", ".jpeg", ".svg"]
        norm_gexts = [ge if ge.startswith(".") else f".{ge}" for ge in self.graphics_extensions]
        if not any(e.lower() == ".svg" for e in norm_gexts):
            norm_gexts.append(".svg")
        # Prefer raster/SVG siblings over .pdf when no PDF rasterizer (gs/gswin*/pdftoppm) is installed
        if not has_pdf_rasterizer:
            ordered_exts = [e for e in norm_gexts if e.lower() != ".pdf"] + [
                e for e in norm_gexts if e.lower() == ".pdf"
            ]
        else:
            ordered_exts = list(norm_gexts)

        candidates: List[str] = []
        if os.path.isabs(rel_clean) or re.match(r"^[A-Za-z]:", rel_clean):
            if not _is_within_root(rel_clean, self.project_root):
                _logger.warning(
                    "Blocked out-of-root absolute figure path (LFI protection): %r",
                    rel_clean,
                )
                return None
            base_no_ext, ext = os.path.splitext(rel_clean)
            if ext.lower() == ".pdf" and not has_pdf_rasterizer:
                for rext in raster_exts:
                    candidates.append(base_no_ext + rext)
                candidates.append(rel_clean)
            else:
                candidates.append(rel_clean)
                if ext.lower() == ".pdf":
                    for rext in raster_exts:
                        candidates.append(base_no_ext + rext)
        else:
            base_no_ext, ext = os.path.splitext(rel_clean)
            for base_dir in search_bases:
                if ext.lower() == ".pdf" and not has_pdf_rasterizer:
                    for rext in raster_exts:
                        candidates.append(os.path.join(base_dir, base_no_ext + rext))
                    candidates.append(os.path.join(base_dir, rel_clean))
                else:
                    candidates.append(os.path.join(base_dir, rel_clean))
                    if not ext:
                        for gext in ordered_exts:
                            candidates.append(os.path.join(base_dir, rel_clean + gext))
                    elif ext.lower() == ".pdf":
                        for rext in raster_exts:
                            candidates.append(os.path.join(base_dir, base_no_ext + rext))

        def _record_sibling_svg(source_asset: str, resolved_key: str) -> None:
            sib_svg = os.path.splitext(source_asset)[0] + ".svg"
            if _is_within_root(sib_svg, self.project_root) and os.path.isfile(sib_svg):
                self._svg_sibling_map[os.path.abspath(resolved_key)] = os.path.abspath(sib_svg)

        blocked_escape = False
        seen_cands = set()
        for cand in candidates:
            if cand in seen_cands:
                continue
            seen_cands.add(cand)
            if not _is_within_root(cand, self.project_root):
                blocked_escape = True
                continue
            if not os.path.isfile(cand):
                continue
            if cand.lower().endswith(".svg"):
                return cand
            if cand.lower().endswith(".pdf"):
                rendered = _render_pdf_page_to_png(cand, self._cache_tmp.name, page=page_num, dpi=self.render_dpi)
                if rendered:
                    # Only map sibling single-page SVG when page= was not specified and PDF is 1 page
                    is_single_page_pdf = True
                    if has_explicit_page_opt or page_num > 1:
                        is_single_page_pdf = False
                    else:
                        try:
                            from pypdf import PdfReader
                            if len(PdfReader(cand).pages) > 1:
                                is_single_page_pdf = False
                        except Exception as exc:
                            log_suppressed(_logger, f"Failed checking PDF page count for {cand!r}", exc)
                    if is_single_page_pdf:
                        _record_sibling_svg(cand, rendered)
                    if os.path.abspath(rendered) not in self._svg_sibling_map:
                        conv_svg = _render_pdf_page_to_svg(cand, self._cache_tmp.name, page=page_num)
                        if conv_svg:
                            self._svg_sibling_map[os.path.abspath(rendered)] = os.path.abspath(conv_svg)
                    return rendered
                continue
            _record_sibling_svg(cand, cand)
            return cand

        if blocked_escape:
            _logger.warning(
                "Blocked out-of-root figure path outside project root (LFI protection): %r",
                rel_clean,
            )
        return None

    def _rasterize_svg_cached(self, svg_path: str) -> Optional[str]:
        """Rasterize an SVG to a 600-DPI lossless PNG inside the managed temporary cache."""
        if not svg_path or not os.path.isfile(svg_path):
            return None
        try:
            target_dpi = max(600, int(self.render_dpi))
            key = hashlib.sha256(
                f"{os.path.abspath(svg_path)}|{target_dpi}|{os.path.getmtime(svg_path)}".encode()
            ).hexdigest()[:16]
            out_png = os.path.join(self._cache_tmp.name, f"svg_{key}.png")
            if os.path.isfile(out_png) and os.path.getsize(out_png) > 64:
                return out_png
            if rasterize_svg_to_png(svg_path, out_png, dpi=target_dpi):
                return out_png
        except Exception as exc:
            log_suppressed(_logger, f"Cached SVG rasterization failed for {svg_path!r}", exc)
        return None

    def _embed_picture_in_run(self, run, img_path: str, max_w: float, max_h: float) -> bool:
        """Embed a figure into `run`, upgrading SVG (or sibling-SVG) assets to native `<asvg:svgBlip>`."""
        if not img_path or not os.path.isfile(img_path):
            return False

        try:
            if img_path.lower().endswith(".svg"):
                png_fallback = self._rasterize_svg_cached(img_path)
                if not png_fallback:
                    sib_png = os.path.splitext(img_path)[0] + ".png"
                    if _is_within_root(sib_png, self.project_root) and os.path.isfile(sib_png):
                        png_fallback = sib_png
                if not png_fallback:
                    return False
                fit_w, _ = self._fit_image_dimensions(png_fallback, max_w, max_h)
                if embed_svg_blip_in_docx_run(run, img_path, png_fallback, fit_w):
                    return True
                run.add_picture(png_fallback, width=Inches(fit_w))
                return True

            abs_img = os.path.abspath(img_path)
            sibling_svg = self._svg_sibling_map.get(abs_img)
            if not sibling_svg:
                cand_svg = os.path.splitext(img_path)[0] + ".svg"
                if _is_within_root(cand_svg, self.project_root) and os.path.isfile(cand_svg):
                    sibling_svg = cand_svg

            if sibling_svg and os.path.isfile(sibling_svg):
                png_fallback = (
                    img_path
                    if img_path.lower().endswith(".png")
                    else (self._rasterize_svg_cached(sibling_svg) or img_path)
                )
                fit_w, _ = self._fit_image_dimensions(png_fallback, max_w, max_h)
                if embed_svg_blip_in_docx_run(run, sibling_svg, png_fallback, fit_w):
                    return True

            fit_w, _ = self._fit_image_dimensions(img_path, max_w, max_h)
            run.add_picture(img_path, width=Inches(fit_w))
            return True
        except Exception as exc:
            log_suppressed(_logger, f"Skipped corrupt or unrecognized image {img_path!r}", exc)
            return False

    def _fit_image_dimensions(self, img_path: str, max_w_in: float, max_h_in: float) -> Tuple[float, Optional[float]]:
        """Compute aspect-preserving `(width_in, height_in)` guaranteed to fit within A4 margins."""
        try:
            with Image.open(img_path) as im:
                w_px, h_px = im.size
                if w_px <= 0 or h_px <= 0:
                    return max_w_in, None
                aspect = h_px / float(w_px)
                target_w = max_w_in
                target_h = target_w * aspect
                if target_h > max_h_in:
                    target_h = max_h_in
                    target_w = target_h / aspect
                return target_w, target_h
        except Exception:
            return max_w_in, None

    def add_heading(
        self,
        text: str,
        level: int = 1,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
        prefix: str = "",
        labels: Optional[List[str]] = None,
        page_break_before: bool = False,
    ) -> None:
        """Add a native Heading 1 through 4 with w:outlineLvl, w:keepNext, and native bookmarks."""
        lvl_bounded = max(1, min(level, 4))
        style_name = f"Heading {lvl_bounded}"

        p = self.doc.add_paragraph(style=style_name)
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.widow_control = True
        if page_break_before and self._has_body_content and not self._at_fresh_page:
            p.paragraph_format.page_break_before = True

        safe_prefix = _strip_xml_illegal_chars(prefix)
        if safe_prefix:
            p.add_run(safe_prefix)

        runs = parse_latex_to_runs(
            _strip_xml_illegal_chars(text),
            bib_db=bib_db,
            cited_keys=cited_keys,
            label_map=label_map,
            nameref_map=nameref_map,
        )
        self._apply_runs(p, runs, inherit_heading=True)

        if labels:
            add_bookmarks_to_paragraph(p, labels, self._bookmark_state)
        self._has_body_content = True
        self._seen_heading = True
        self._at_fresh_page = False

    def _detect_frontmatter_role(self, text: str) -> Optional[str]:
        """Classify unwrapped journal `\\twocolumn[...]` frontmatter blocks for crisp semantic Word styling."""
        if self._seen_heading:
            return None
        s = (text or "").strip()
        if not s.startswith("{"):
            return None
        head = s[:120]
        if r"\hfill" in s and re.search(r"\\(?:footnotesize|scriptsize)(?![a-zA-Z])", head) and r"\bfseries" in head:
            return "banner"
        if re.search(r"\\(?:LARGE|Huge|huge)(?![a-zA-Z])", head):
            return "article_title"
        if re.search(r"\\(?:normalsize|large|Large)(?![a-zA-Z])", head) and r"\bfseries" in head:
            return "authors"
        if re.search(r"\\(?:footnotesize|scriptsize|small)(?![a-zA-Z])", head) and r"\itshape" in head:
            return "affiliation"
        return None

    def add_paragraph(
        self,
        text: str,
        style: str = "Normal",
        bullet: bool = False,
        numbered: bool = False,
        list_label: Optional[str] = None,
        ilvl: int = 0,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
        alignment: Optional[int] = None,
        labels: Optional[List[str]] = None,
    ) -> None:
        """Add body paragraph with strict uniform typography (#38) and widow/orphan control."""
        if not text:
            return

        fm_role: Optional[str] = None
        eff_text = text
        if style == "Normal" and not bullet and not numbered and not list_label:
            fm_role = self._detect_frontmatter_role(text)
            if fm_role == "banner":
                eff_text = re.sub(r"\\hfill(?![a-zA-Z])", "  —  ", eff_text)

        runs = parse_latex_to_runs(
            eff_text,
            bib_db=bib_db,
            cited_keys=cited_keys,
            label_map=label_map,
            nameref_map=nameref_map,
        )
        if not runs or not "".join(r.get("text", "") for r in runs).strip():
            return

        eff_style = style
        eff_align = alignment
        color_rgb: Tuple[int, int, int] = (31, 41, 55)
        font_sz_override: Optional[float] = None

        if fm_role == "banner":
            eff_style = "Subtitle"
            eff_align = WD_ALIGN_PARAGRAPH.LEFT
            color_rgb = (0, 51, 102)
            font_sz_override = 8.5
        elif fm_role == "article_title":
            eff_style = "Title"
            eff_align = WD_ALIGN_PARAGRAPH.LEFT if r"\raggedright" in text else WD_ALIGN_PARAGRAPH.CENTER
            color_rgb = (0, 51, 102)
            font_sz_override = 15.5
        elif fm_role == "authors":
            eff_style = "Subtitle"
            eff_align = WD_ALIGN_PARAGRAPH.LEFT
            color_rgb = (15, 23, 42)
            font_sz_override = 10.5
        elif fm_role == "affiliation":
            eff_style = "Subtitle"
            eff_align = WD_ALIGN_PARAGRAPH.LEFT
            color_rgb = (71, 85, 105)
            font_sz_override = 9.0

        try:
            p = self.doc.add_paragraph(style=eff_style)
        except KeyError:
            eff_style = "Normal"
            p = self.doc.add_paragraph(style="Normal")
        self._ensure_explicit_normal_style(p, eff_style)
        p.paragraph_format.widow_control = True
        pPr = p._p.get_or_add_pPr()
        if eff_align is not None:
            p.alignment = eff_align

        if fm_role == "banner":
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            pPr.append(
                parse_xml(
                    f'<w:pBdr {nsdecls("w")}>'
                    f'<w:bottom w:val="single" w:sz="6" w:space="3" w:color="003366"/>'
                    f"</w:pBdr>"
                )
            )
        elif fm_role == "article_title":
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.line_spacing = 1.15
            p.paragraph_format.keep_with_next = True
        elif fm_role == "authors":
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.keep_with_next = True
        elif fm_role == "affiliation":
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15

        style_sizes = {
            "Normal": self.body_font_size_pt,
            "Title": 16.0,
            "Subtitle": 11.5,
            "Caption": 9.5,
            "TableNote": 8.5,
            "Bibliography": 10.0,
            "TOCEntry": 10.0,
            "CalloutQuote": 10.5,
            "EquationText": 10.5,
        }
        font_sz = font_sz_override if font_sz_override is not None else style_sizes.get(eff_style, self.body_font_size_pt)
        mono_sz = max(8.0, self.body_font_size_pt - 1.5) if eff_style == "Normal" else max(8.0, font_sz - 1.0)

        if bullet or numbered or list_label:
            left_in = 0.35 + (0.25 * max(0, ilvl))
            p.paragraph_format.left_indent = Inches(left_in)
            p.paragraph_format.first_line_indent = Inches(-0.22)
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(3)
            lbl_txt = _strip_xml_illegal_chars(list_label or ("•" if bullet else "1."))
            r_b = p.add_run(f"{lbl_txt}  ")
            r_b.font.name = "Calibri"
            r_b.font.size = Pt(font_sz)
            r_b.bold = bool(numbered)
            r_b.font.color.rgb = RGBColor(30, 58, 138)

        self._apply_runs(
            p,
            runs,
            font_name="Calibri",
            font_size_pt=font_sz,
            mono_size_pt=mono_sz,
            color_rgb=color_rgb,
        )
        if labels:
            add_bookmarks_to_paragraph(p, labels, self._bookmark_state)
        self._has_body_content = True
        self._at_fresh_page = False

    def add_latex_list(
        self,
        list_block: str,
        list_type: str = "itemize",
        ilvl: int = 0,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Parse and render a LaTeX `itemize` / `enumerate` / `description` block (including nesting)."""
        open_m = re.match(r"^\s*\\begin\{(itemize|enumerate|description)\}(?:\[([^\]]*)\])?", list_block, re.DOTALL)
        if not open_m:
            return
        env_name = open_m.group(1)
        opt_str = open_m.group(2) or ""
        end_tag = f"\\end{{{env_name}}}"
        end_idx = list_block.rfind(end_tag)
        body = list_block[open_m.end() : end_idx if end_idx != -1 else len(list_block)].strip()

        enum_fmt = "arabic"
        if any(x in opt_str for x in (r"\Alph*", "Alph*", "A.")):
            enum_fmt = "alpha_upper"
        elif any(x in opt_str for x in (r"\alph*", "alph*", "a.")):
            enum_fmt = "alpha_lower"
        elif any(x in opt_str for x in (r"\roman*", "roman*", "(i)")):
            enum_fmt = "roman_lower"

        items: List[Tuple[Optional[str], str]] = []
        pos = 0
        n = len(body)
        depth = 0
        cur_label: Optional[str] = None
        cur_buf: List[str] = []
        seen_first = False

        # Track nested list environment depth so only top-level \item tokens split items at this ilvl
        while pos < n:
            if body.startswith(r"\begin{itemize}", pos) or body.startswith(r"\begin{enumerate}", pos) or body.startswith(r"\begin{description}", pos):
                depth += 1
                cur_buf.append(body[pos])
                pos += 1
                continue
            if body.startswith(r"\end{itemize}", pos) or body.startswith(r"\end{enumerate}", pos) or body.startswith(r"\end{description}", pos):
                depth = max(0, depth - 1)
                cur_buf.append(body[pos])
                pos += 1
                continue
            if depth == 0 and re.match(r"\\item(?![a-zA-Z])", body[pos:]):
                if seen_first:
                    items.append((cur_label, "".join(cur_buf).strip()))
                seen_first = True
                cur_buf = []
                cur_label = None
                pos += 5
                while pos < n and body[pos].isspace():
                    pos += 1
                if pos < n and body[pos] == "[":
                    lbl_inner, next_p = extract_balanced_arg(body, pos, "[", "]")
                    if lbl_inner is not None:
                        cur_label = clean_plain_text(lbl_inner, bib_db, cited_keys, label_map, nameref_map)
                        pos = next_p
                continue
            cur_buf.append(body[pos])
            pos += 1

        if seen_first:
            items.append((cur_label, "".join(cur_buf).strip()))

        def _to_roman_lower(num_v: int) -> str:
            val_n = max(1, int(num_v))
            table = (
                (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"),
                (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
                (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
            )
            res_r: List[str] = []
            for Arabic, sym in table:
                while val_n >= Arabic:
                    res_r.append(sym)
                    val_n -= Arabic
            return "".join(res_r)

        def _to_alpha(num_v: int, upper: bool) -> str:
            val_n = max(1, int(num_v))
            base_o = ord("A") if upper else ord("a")
            chars_a: List[str] = []
            while val_n > 0:
                val_n -= 1
                chars_a.append(chr(base_o + (val_n % 26)))
                val_n //= 26
            return "".join(reversed(chars_a))

        def _find_matching_list_end(text_s: str, sub_env: str, start_after_open: int) -> int:
            open_tok = f"\\begin{{{sub_env}}}"
            close_tok = f"\\end{{{sub_env}}}"
            d_lvl = 1
            k = start_after_open
            tn = len(text_s)
            while k < tn:
                nxt_o = text_s.find(open_tok, k)
                nxt_c = text_s.find(close_tok, k)
                if nxt_c == -1:
                    return -1
                if nxt_o != -1 and nxt_o < nxt_c:
                    d_lvl += 1
                    k = nxt_o + len(open_tok)
                else:
                    d_lvl -= 1
                    if d_lvl == 0:
                        return nxt_c + len(close_tok)
                    k = nxt_c + len(close_tok)
            return -1

        nested_list_re = re.compile(r"\\begin\{(itemize|enumerate|description)\}")
        for idx, (custom_lbl, raw_item) in enumerate(items, start=1):
            if custom_lbl:
                lbl = custom_lbl
            elif env_name == "enumerate":
                if enum_fmt == "alpha_upper":
                    lbl = f"{_to_alpha(idx, True)}."
                elif enum_fmt == "alpha_lower":
                    lbl = f"({_to_alpha(idx, False)})"
                elif enum_fmt == "roman_lower":
                    lbl = f"({_to_roman_lower(idx)})"
                else:
                    lbl = f"{idx}."
            else:
                lbl = "•" if ilvl == 0 else ("–" if ilvl == 1 else "▪")

            if nested_list_re.search(raw_item):
                seg_pos = 0
                emitted_parent_lbl = False
                while seg_pos < len(raw_item):
                    nm = nested_list_re.search(raw_item, seg_pos)
                    if not nm:
                        tail_s = raw_item[seg_pos:].strip()
                        if tail_s:
                            self.add_paragraph(
                                tail_s,
                                numbered=(env_name == "enumerate") if not emitted_parent_lbl else False,
                                bullet=(env_name != "enumerate") if not emitted_parent_lbl else False,
                                list_label=lbl if not emitted_parent_lbl else None,
                                ilvl=ilvl,
                                bib_db=bib_db,
                                cited_keys=cited_keys,
                                label_map=label_map,
                                nameref_map=nameref_map,
                            )
                            emitted_parent_lbl = True
                        break
                    sub_env = nm.group(1)
                    end_sub = _find_matching_list_end(raw_item, sub_env, nm.end())
                    if end_sub == -1:
                        tail_s = raw_item[seg_pos:].strip()
                        if tail_s:
                            self.add_paragraph(
                                tail_s,
                                numbered=(env_name == "enumerate") if not emitted_parent_lbl else False,
                                bullet=(env_name != "enumerate") if not emitted_parent_lbl else False,
                                list_label=lbl if not emitted_parent_lbl else None,
                                ilvl=ilvl,
                                bib_db=bib_db,
                                cited_keys=cited_keys,
                                label_map=label_map,
                                nameref_map=nameref_map,
                            )
                            emitted_parent_lbl = True
                        break
                    before_s = raw_item[seg_pos : nm.start()].strip()
                    if before_s:
                        self.add_paragraph(
                            before_s,
                            numbered=(env_name == "enumerate") if not emitted_parent_lbl else False,
                            bullet=(env_name != "enumerate") if not emitted_parent_lbl else False,
                            list_label=lbl if not emitted_parent_lbl else None,
                            ilvl=ilvl,
                            bib_db=bib_db,
                            cited_keys=cited_keys,
                            label_map=label_map,
                            nameref_map=nameref_map,
                        )
                        emitted_parent_lbl = True
                    elif not emitted_parent_lbl:
                        self.add_paragraph(
                            "\u00a0",
                            numbered=(env_name == "enumerate"),
                            bullet=(env_name != "enumerate"),
                            list_label=lbl,
                            ilvl=ilvl,
                        )
                        emitted_parent_lbl = True
                    sub_block = raw_item[nm.start() : end_sub]
                    self.add_latex_list(
                        sub_block,
                        list_type=sub_env,
                        ilvl=ilvl + 1,
                        bib_db=bib_db,
                        cited_keys=cited_keys,
                        label_map=label_map,
                        nameref_map=nameref_map,
                    )
                    seg_pos = end_sub
                continue

            self.add_paragraph(
                raw_item,
                numbered=(env_name == "enumerate"),
                bullet=(env_name != "enumerate"),
                list_label=lbl,
                ilvl=ilvl,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
            )

    def _attach_table_tc_marker(
        self,
        tbl,
        tab_num: Optional[str],
        short_caption: Optional[str],
        fallback_caption: Optional[str],
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Append a hidden Word `TC "Table X.Y: Short Title" \\f T \\l 1` field to the table's caption paragraph."""
        if not tab_num:
            return
        cap_src = short_caption if (short_caption and short_caption.strip()) else fallback_caption
        if not cap_src:
            return
        clean_short = clean_plain_text(cap_src, bib_db, None, label_map, nameref_map)
        if not clean_short:
            return
        body = self.doc.element.body
        tbl_el = tbl._tbl
        children = list(body)
        try:
            t_idx = children.index(tbl_el)
        except ValueError:
            return
        if t_idx <= 0:
            return
        prev_el = children[t_idx - 1]
        if prev_el.tag != qn("w:p"):
            return
        # Only inject hidden TC marker into an actual Caption paragraph, never unrelated body prose
        prev_pPr = prev_el.find(qn("w:pPr"))
        prev_st = prev_pPr.find(qn("w:pStyle")) if prev_pPr is not None else None
        if prev_st is None or prev_st.get(qn("w:val")) != "Caption":
            return
        from docx.text.paragraph import Paragraph
        p_cap = Paragraph(prev_el, self.doc)
        _append_tc_field(p_cap, f"Table {tab_num}: {clean_short}", "T", level=1)

    def add_table(
        self,
        caption: Optional[str],
        rows: List[Any],
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
        footnotes: Optional[List[str]] = None,
        tab_num: Optional[str] = None,
        raw_caption: Optional[str] = None,
        force_landscape: bool = False,
        labels: Optional[List[str]] = None,
        header_row_count: Optional[int] = None,
        diag_cells: Optional[Dict[Tuple[int, int], Dict[str, str]]] = None,
        short_caption: Optional[str] = None,
    ) -> None:
        """Add a styled OpenXML table, auto-rotating to landscape when wide (>= 6 cols)."""
        if not rows:
            return

        def _safe_span(val: Any) -> int:
            try:
                return max(1, int(val))
            except (TypeError, ValueError):
                return 1

        def _row_w(r: Any) -> int:
            if isinstance(r, dict):
                if r.get("is_panel"):
                    return _safe_span(r.get("span", 1))
                if r.get("is_highlighted"):
                    return sum(_safe_span(c[1]) if (isinstance(c, tuple) and len(c) >= 2) else 1 for c in r.get("cells", []))
            if isinstance(r, list):
                return sum(_safe_span(c[1]) if (isinstance(c, tuple) and len(c) >= 2) else 1 for c in r)
            return 1

        # Rotate wide tables (>= 6 effective columns) into an isolated landscape section and restore portrait afterward
        non_panel_w = [_row_w(r) for r in rows if not (isinstance(r, dict) and r.get("is_panel"))]
        target_cols = max(non_panel_w) if non_panel_w else max((_row_w(r) for r in rows), default=1)
        target_cols = max(1, target_cols)
        is_wide = force_landscape or (target_cols >= 6)

        # Always include canonical float bookmark (e.g. tab_4_3 -> ref_tab_4_3) alongside LaTeX \label{} keys
        # so zero-reset LOT PAGEREF links resolve 100% cleanly on open in Microsoft Word.
        merged_labels: List[str] = list(labels or [])
        if tab_num:
            canon_tab_bm = self._canonical_float_bookmark("Table", tab_num)
            if canon_tab_bm and canon_tab_bm not in merged_labels:
                merged_labels.append(canon_tab_bm)

        if is_wide and not self.is_landscape:
            self.start_landscape()
            format_docx_table(
                self.doc,
                caption,
                rows,
                is_landscape=True,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
                footnotes=footnotes,
                tab_num=tab_num,
                raw_caption=raw_caption,
                labels=merged_labels or None,
                bookmark_state=self._bookmark_state,
                header_row_count=header_row_count,
            )
            if self.doc.tables:
                self._polish_publication_table(
                    self.doc.tables[-1],
                    target_cols=target_cols,
                    rows=rows,
                    header_row_count=header_row_count,
                    has_footnotes=bool(footnotes),
                    diag_cells=diag_cells,
                )
                self._attach_table_tc_marker(
                    self.doc.tables[-1],
                    tab_num=tab_num,
                    short_caption=short_caption,
                    fallback_caption=raw_caption or caption,
                    bib_db=bib_db,
                    label_map=label_map,
                    nameref_map=nameref_map,
                )
            self.end_landscape()
        else:
            if not caption and not raw_caption:
                self._ensure_inter_table_separator()
            format_docx_table(
                self.doc,
                caption,
                rows,
                is_landscape=self.is_landscape,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
                footnotes=footnotes,
                tab_num=tab_num,
                raw_caption=raw_caption,
                labels=merged_labels or None,
                bookmark_state=self._bookmark_state,
                header_row_count=header_row_count,
            )
            if self.doc.tables:
                self._polish_publication_table(
                    self.doc.tables[-1],
                    target_cols=target_cols,
                    rows=rows,
                    header_row_count=header_row_count,
                    has_footnotes=bool(footnotes),
                    diag_cells=diag_cells,
                )
                self._attach_table_tc_marker(
                    self.doc.tables[-1],
                    tab_num=tab_num,
                    short_caption=short_caption,
                    fallback_caption=raw_caption or caption,
                    bib_db=bib_db,
                    label_map=label_map,
                    nameref_map=nameref_map,
                )
        self._has_body_content = True
        self._at_fresh_page = False

    def _render_single_equation_row(
        self,
        omml_paras: list,
        fallback_latex: str = "",
        eq_num: Optional[str] = None,
        labels: Optional[List[str]] = None,
        trailing_space_pt: float = 4.0,
        keep_with_next: bool = False,
        tag_bare: bool = False,
    ) -> None:
        # Borderless 2-column <w:cantSplit/> layout: centered native OMML (avail - 0.85 in) + right-aligned (X.Y) number
        if not keep_with_next:
            self._ensure_inter_table_separator()
        tbl = self.doc.add_table(rows=1, cols=2)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        tbl._tbl.tblPr.append(
            parse_xml(
                f"""
                <w:tblBorders {nsdecls("w")}>
                    <w:top w:val="none"/><w:left w:val="none"/>
                    <w:bottom w:val="none"/><w:right w:val="none"/>
                    <w:insideH w:val="none"/><w:insideV w:val="none"/>
                </w:tblBorders>
                """
            )
        )
        trPr = tbl.rows[0]._tr.get_or_add_trPr()
        trPr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))

        avail_dxa = self._available_content_width_dxa()
        num_dxa = 1224  # 0.85 in
        eq_dxa = max(3600, avail_dxa - num_dxa)
        self._set_table_explicit_dxa_widths(tbl, [eq_dxa, num_dxa])
        c_eq = tbl.rows[0].cells[0]
        c_num = tbl.rows[0].cells[1]

        for c in (c_eq, c_num):
            c._tc.get_or_add_tcPr().append(parse_xml(f'<w:vAlign {nsdecls("w")} w:val="center"/>'))

        def _harden_eq_para(para, kwn: bool = False) -> None:
            para.paragraph_format.widow_control = True
            para.paragraph_format.keep_together = True
            if kwn:
                para.paragraph_format.keep_with_next = True
            pPr = para._p.get_or_add_pPr()
            if pPr.find(qn("w:widowControl")) is None:
                pPr.append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))

        p_eq = c_eq.paragraphs[0]
        p_eq.style = "EquationText"
        p_eq.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_eq.paragraph_format.space_before = Pt(3)
        p_eq.paragraph_format.space_after = Pt(max(3.0, trailing_space_pt))
        _harden_eq_para(p_eq, kwn=keep_with_next)

        if omml_paras:
            for idx, omp in enumerate(omml_paras):
                target_p = p_eq if idx == 0 else c_eq.add_paragraph(style="EquationText")
                target_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _harden_eq_para(target_p, kwn=(keep_with_next or idx < len(omml_paras) - 1))
                target_p._p.append(omp)
        elif fallback_latex:
            clean_eq = clean_plain_text(fallback_latex)
            r = p_eq.add_run(clean_eq)
            r.font.name = "Cambria Math"
            r.font.size = Pt(10.5)

        if labels:
            add_bookmarks_to_paragraph(p_eq, labels, self._bookmark_state)

        p_num = c_num.paragraphs[0]
        p_num.style = "EquationText"
        p_num.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p_num.paragraph_format.space_before = Pt(3)
        p_num.paragraph_format.space_after = Pt(max(3.0, trailing_space_pt))
        _harden_eq_para(p_num, kwn=keep_with_next)
        if eq_num:
            rn = p_num.add_run(eq_num if tag_bare else f"({eq_num})")
            rn.font.name = "Calibri"
            rn.font.size = Pt(10.0)
            rn.font.color.rgb = RGBColor(71, 85, 105)

        self._has_body_content = True
        self._at_fresh_page = False

    def add_equation(
        self,
        eq_latex: str,
        eq_num: Optional[str] = None,
        label_map: Optional[Dict[str, str]] = None,
        labels: Optional[List[str]] = None,
    ) -> None:
        """Render a display equation or subequations block as native Word OMML with `(X.Y)` / `(X.Ya)` numbers."""
        self.equations_rendered += 1

        if r"\begin{subequations}" in str(eq_latex or ""):
            sub_rows = latex_subequations_to_omml_rows(eq_latex, base_num=eq_num, label_map=label_map)
            if sub_rows:
                self.omml_equations_rendered += 1
                extra_outer = list(labels or [])
                for idx, (omp, sub_num, row_labels) in enumerate(sub_rows):
                    combined_labels = list(row_labels)
                    if idx == 0:
                        for lb in extra_outer:
                            if lb not in combined_labels:
                                combined_labels.append(lb)
                    # Chain keep_with_next across subequation rows so (X.Ya)..(X.Yz) stay visually grouped on one page
                    is_last = idx == len(sub_rows) - 1
                    self._render_single_equation_row(
                        [omp],
                        eq_num=sub_num,
                        labels=combined_labels,
                        trailing_space_pt=4.0 if is_last else 0.0,
                        keep_with_next=not is_last,
                    )
                return

        explicit_tag, is_tag_starred = extract_equation_tag(eq_latex)
        eff_eq_num = explicit_tag if explicit_tag is not None else eq_num

        omml_paras = latex_equation_to_omml_paras(eq_latex)
        if omml_paras:
            self.omml_equations_rendered += 1
        self._render_single_equation_row(
            omml_paras,
            fallback_latex=eq_latex,
            eq_num=eff_eq_num,
            labels=labels,
            trailing_space_pt=4.0,
            tag_bare=bool(explicit_tag is not None and is_tag_starred),
        )

    def _render_shaded_abstract_paragraphs(
        self,
        body: str,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Render an abstract/summary box (`\\colorbox{absbg}{\\parbox{...}{...}}`) as crisp shaded Word paragraphs."""
        raw_paras = [
            p.strip()
            for p in re.split(r"\n\s*\n|\\par(?![a-zA-Z])", body or "")
            if p.strip()
        ]
        rendered: List[Tuple[str, List[Dict[str, Any]]]] = []
        for rp in raw_paras:
            runs = parse_latex_to_runs(
                rp,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
            )
            plain = "".join(r.get("text", "") for r in runs).strip()
            if runs and plain:
                rendered.append((plain, runs))
        if not rendered:
            return

        total = len(rendered)
        for idx, (plain, runs) in enumerate(rendered):
            p = self.doc.add_paragraph(style="CalloutQuote")
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.left_indent = Inches(0.12)
            p.paragraph_format.right_indent = Inches(0.08)
            p.paragraph_format.widow_control = True
            pPr = p._p.get_or_add_pPr()
            pPr.append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))
            pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="F4F7FA"/>'))
            pPr.append(
                parse_xml(
                    f'<w:pBdr {nsdecls("w")}>'
                    f'<w:left w:val="single" w:sz="24" w:space="8" w:color="003366"/>'
                    f'<w:top w:val="single" w:sz="4" w:space="6" w:color="D8E2EC"/>'
                    f'<w:right w:val="single" w:sz="4" w:space="8" w:color="D8E2EC"/>'
                    f'<w:bottom w:val="single" w:sz="4" w:space="6" w:color="D8E2EC"/>'
                    f'<w:between w:val="none"/>'
                    f"</w:pBdr>"
                )
            )
            is_heading_line = idx == 0 and plain.lower() in ("abstract", "summary", "structured abstract")
            if is_heading_line:
                p.paragraph_format.space_before = Pt(4)
                p.paragraph_format.space_after = Pt(3)
                p.paragraph_format.keep_with_next = True
                for cr in runs:
                    cr["bold"] = True
                self._apply_runs(
                    p,
                    runs,
                    font_name="Calibri",
                    font_size_pt=10.5,
                    mono_size_pt=9.0,
                    color_rgb=(0, 51, 102),
                )
            else:
                p.paragraph_format.line_spacing = 1.18
                p.paragraph_format.space_before = Pt(2)
                p.paragraph_format.space_after = Pt(8 if idx == total - 1 else 4)
                self._apply_runs(
                    p,
                    runs,
                    font_name="Calibri",
                    font_size_pt=9.5,
                    mono_size_pt=8.5,
                    color_rgb=(31, 41, 55),
                )
        self._has_body_content = True
        self._at_fresh_page = False

    def add_callout_box(
        self,
        tcolorbox_block: str,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Render a LaTeX `tcolorbox` or abstract box cleanly with ZERO empty ghost `CalloutQuote` paragraphs."""
        opts = ""
        body = tcolorbox_block
        m_open = re.match(r"^\s*\\begin\{tcolorbox\}", tcolorbox_block)
        if m_open:
            pos = m_open.end()
            while pos < len(tcolorbox_block) and tcolorbox_block[pos].isspace():
                pos += 1
            if pos < len(tcolorbox_block) and tcolorbox_block[pos] == "[":
                opt_inner, next_p = extract_balanced_arg(tcolorbox_block, pos, "[", "]")
                if opt_inner is not None:
                    opts = opt_inner
                    pos = next_p
            end_idx = tcolorbox_block.rfind(r"\end{tcolorbox}")
            body = tcolorbox_block[pos : end_idx if end_idx != -1 else len(tcolorbox_block)].strip()

        if "abstractbox=true" in opts:
            self._render_shaded_abstract_paragraphs(
                body,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
            )
            return

        box_title = ""
        tm = re.search(r"title\s*=\s*", opts)
        if tm:
            tpos = tm.end()
            if tpos < len(opts) and opts[tpos] == "{":
                t_in, _ = extract_balanced_arg(opts, tpos)
                box_title = (t_in or "").strip()
            else:
                end_c = opts.find(",", tpos)
                box_title = opts[tpos : end_c if end_c != -1 else len(opts)].strip()

        accent = "003366"
        bg_fill = "F8FAFC"
        opts_low = opts.lower()
        if "maroon" in opts_low or "yellow" in opts_low:
            accent = "881337"
            bg_fill = "FEFCE8"
        elif "darkorchid" in opts_low or "purple" in opts_low:
            accent = "6B21A8"
            bg_fill = "FAF5FF"
        elif "forestgreen" in opts_low or "green" in opts_low:
            accent = "166534"
            bg_fill = "F0FDF4"
        elif "teal" in opts_low:
            accent = "0F766E"
            bg_fill = "F0FDFA"

        inner_tab = re.search(r"(\\begin\{(?:tabularx|tabular)\*?\}.*?\\end\{(?:tabularx|tabular)\*?\})", body, re.DOTALL)
        if inner_tab:
            before = body[: inner_tab.start()].strip()
            after = body[inner_tab.end() :].strip()
            if before:
                self.add_callout_box(before, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map, nameref_map=nameref_map)
            tb = parse_latex_table_block_rich(inner_tab.group(1), bib_db=bib_db, cited_keys=cited_keys, label_map=label_map, nameref_map=nameref_map)
            if tb.rows:
                self.add_table(None, tb.rows, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map, nameref_map=nameref_map, footnotes=tb.footnotes)
            if after:
                self.add_callout_box(after, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map, nameref_map=nameref_map)
            return

        # Pre-parse callout lines so an empty tcolorbox never creates a ghost table or empty CalloutQuote paragraph
        body_clean = re.sub(r"\\begin\{(?:itemize|enumerate)\}(?:\[[^\]]*\])?", "\n\n", body)
        body_clean = re.sub(r"\\end\{(?:itemize|enumerate)\}", "\n\n", body_clean)
        body_clean = re.sub(r"\\item(?:\[[^\]]*\])?\s*", "\n\n• ", body_clean)

        # Preserve \begin{flushright}...\end{flushright} alignment inside signature/declaration boxes
        segments: List[Tuple[str, Optional[int]]] = []
        fr_pat = re.compile(r"\\begin\{flushright\}(.*?)\\end\{flushright\}", re.DOTALL)
        cur_p = 0
        for fm in fr_pat.finditer(body_clean):
            if fm.start() > cur_p:
                segments.append((body_clean[cur_p : fm.start()], None))
            segments.append((fm.group(1), WD_ALIGN_PARAGRAPH.RIGHT))
            cur_p = fm.end()
        if cur_p < len(body_clean):
            segments.append((body_clean[cur_p:], None))

        parsed_lines: List[Tuple[List[Dict[str, Any]], Optional[int]]] = []
        for seg_txt, seg_align in segments:
            # Split cleanly on blank lines, \par, and explicit \\ linebreaks so lines never glue together
            raw_chunks = re.split(r"\n\s*\n|\\par(?![a-zA-Z])|\\\\(?:\*)?(?:\[[^\]]*\])?", seg_txt)
            for chunk in raw_chunks:
                chunk_s = chunk.strip()
                if not chunk_s:
                    continue
                runs = parse_latex_to_runs(
                    chunk_s,
                    bib_db=bib_db,
                    cited_keys=cited_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                )
                if runs and "".join(r.get("text", "") for r in runs).strip():
                    parsed_lines.append((runs, seg_align))

        title_runs: List[Dict[str, Any]] = []
        if box_title:
            title_runs = parse_latex_to_runs(
                box_title,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
            )
            if not "".join(r.get("text", "") for r in title_runs).strip():
                title_runs = []

        if not title_runs and not parsed_lines:
            return

        self._ensure_inter_table_separator()
        tbl = self.doc.add_table(rows=1, cols=1)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        self._set_table_explicit_dxa_widths(tbl, [self._available_content_width_dxa()])
        trPr = tbl.rows[0]._tr.get_or_add_trPr()
        trPr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))

        cell = tbl.rows[0].cells[0]
        tcPr = cell._tc.get_or_add_tcPr()
        tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="{bg_fill}"/>'))
        tcPr.append(
            parse_xml(
                f'<w:tcBorders {nsdecls("w")}>'
                f'<w:left w:val="single" w:sz="24" w:color="{accent}"/>'
                f'<w:top w:val="single" w:sz="4" w:color="CBD5E1"/>'
                f'<w:right w:val="single" w:sz="4" w:color="CBD5E1"/>'
                f'<w:bottom w:val="single" w:sz="4" w:color="CBD5E1"/>'
                f"</w:tcBorders>"
            )
        )
        tcPr.append(
            parse_xml(
                f'<w:tcMar {nsdecls("w")}>'
                f'<w:top w:w="120" w:type="dxa"/><w:bottom w:w="120" w:type="dxa"/>'
                f'<w:left w:w="180" w:type="dxa"/><w:right w:w="160" w:type="dxa"/>'
                f"</w:tcMar>"
            )
        )

        first_p_used = False

        def _next_cell_p(align_override: Optional[int] = None):
            nonlocal first_p_used
            if not first_p_used:
                first_p_used = True
                p = cell.paragraphs[0]
                p.style = "CalloutQuote"
            else:
                p = cell.add_paragraph(style="CalloutQuote")
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.line_spacing = 1.2
            p.paragraph_format.widow_control = True
            if align_override is not None:
                p.alignment = align_override
            return p

        if title_runs:
            pt = _next_cell_p()
            for cr in title_runs:
                cr["bold"] = True
            self._apply_runs(pt, title_runs, font_name="Calibri", font_size_pt=10.5, color_rgb=(0, 51, 102))

        for runs, seg_align in parsed_lines:
            pc = _next_cell_p(align_override=seg_align)
            self._apply_runs(pc, runs, font_name="Calibri", font_size_pt=10.0, mono_size_pt=9.0)

        self._has_body_content = True
        self._at_fresh_page = False

    def add_code_block(
        self,
        code_block: str,
        caption: Optional[str] = None,
        labels: Optional[List[str]] = None,
        language: Optional[str] = None,
    ) -> None:
        """Add a syntax-highlighted code block (`lstlisting`, `minted`, `verbatim`, or raw text)."""
        raw = code_block
        lst_labels = list(labels or [])
        detected_lang = (language or "").strip()

        def _extract_language_from_opts(opt_str: str) -> str:
            lm = re.search(r"language\s*=\s*", opt_str, re.IGNORECASE)
            if not lm:
                return ""
            lpos = lm.end()
            if lpos < len(opt_str) and opt_str[lpos] == "{":
                lang_in, _ = extract_balanced_arg(opt_str, lpos)
                val = (lang_in or "").strip()
            else:
                end_c = opt_str.find(",", lpos)
                val = opt_str[lpos : end_c if end_c != -1 else len(opt_str)].strip()
            # Handle listings dialect prefix such as "[LaTeX]TeX"
            if val.startswith("[") and "]" in val:
                dialect = val[1 : val.index("]")].strip()
                base = val[val.index("]") + 1 :].strip()
                return dialect or base
            return val

        # Normalize listings/minted/verbatim headers, extract caption/language/labels, then tokenize via syntax_highlighter
        lst_m = re.match(r"^\s*\\begin\{(lstlisting\*?)\}", raw)
        mint_m = re.match(r"^\s*\\begin\{(minted\*?)\}", raw)
        if lst_m:
            env_name = lst_m.group(1)
            pos = lst_m.end()
            while pos < len(raw) and raw[pos].isspace():
                pos += 1
            if pos < len(raw) and raw[pos] == "[":
                opt_inner, pos = extract_balanced_arg(raw, pos, "[", "]")
                if opt_inner:
                    if not caption:
                        cm = re.search(r"(?<![A-Za-z])caption\s*=\s*\{", opt_inner)
                        if cm:
                            c_in, _ = extract_balanced_arg(opt_inner, cm.end() - 1)
                            if c_in:
                                caption = clean_plain_text(c_in)
                        else:
                            cm2 = re.search(r"(?<![A-Za-z])caption\s*=\s*([^,\]]+)", opt_inner)
                            if cm2:
                                caption = clean_plain_text(cm2.group(1).strip())
                    if not detected_lang:
                        detected_lang = _extract_language_from_opts(opt_inner)
                    for lm in re.finditer(r"(?<![A-Za-z])label\s*=\s*\{?([^},\]]+)\}?", opt_inner):
                        lb = lm.group(1).strip()
                        if lb and lb not in lst_labels:
                            lst_labels.append(lb)
            end_i = raw.rfind(f"\\end{{{env_name}}}")
            raw = raw[pos : end_i if end_i != -1 else len(raw)].strip("\n")
        elif mint_m:
            env_name = mint_m.group(1)
            pos = mint_m.end()
            while pos < len(raw) and raw[pos].isspace():
                pos += 1
            if pos < len(raw) and raw[pos] == "[":
                opt_inner, pos = extract_balanced_arg(raw, pos, "[", "]")
                if opt_inner:
                    for lm in re.finditer(r"(?<![A-Za-z])label\s*=\s*\{?([^},\]]+)\}?", opt_inner):
                        lb = lm.group(1).strip()
                        if lb and lb not in lst_labels:
                            lst_labels.append(lb)
                while pos < len(raw) and raw[pos].isspace():
                    pos += 1
            if pos < len(raw) and raw[pos] == "{":
                mint_lang, pos = extract_balanced_arg(raw, pos)
                if mint_lang and not detected_lang:
                    detected_lang = mint_lang.strip()
            end_i = raw.rfind(f"\\end{{{env_name}}}")
            raw = raw[pos : end_i if end_i != -1 else len(raw)].strip("\n")
        elif re.match(r"^\s*\\begin\{verbatim\*?\}", raw):
            raw = re.sub(r"^\s*\\begin\{verbatim\*?\}\s*", "", raw)
            raw = re.sub(r"\s*\\end\{verbatim\*?\}\s*$", "", raw)

        raw = _strip_xml_illegal_chars(raw)
        caption = _strip_xml_illegal_chars(caption) if caption else caption

        bm_placed = False
        if caption:
            p_cap = self.doc.add_paragraph(style="Caption")
            p_cap.paragraph_format.keep_with_next = True
            p_cap.paragraph_format.widow_control = True
            r_c = p_cap.add_run(caption)
            r_c.font.name = "Calibri"
            r_c.font.size = Pt(9.5)
            r_c.bold = True
            if lst_labels:
                add_bookmarks_to_paragraph(p_cap, lst_labels, self._bookmark_state)
                bm_placed = True

        if not caption:
            self._ensure_inter_table_separator()
        tbl = self.doc.add_table(rows=1, cols=1)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        self._set_table_explicit_dxa_widths(tbl, [self._available_content_width_dxa()])
        _insert_tblpr_child(
            tbl._tbl.tblPr,
            parse_xml(
                f'<w:tblBorders {nsdecls("w")}>'
                '<w:top w:val="none"/><w:left w:val="none"/>'
                '<w:bottom w:val="none"/><w:right w:val="none"/>'
                '<w:insideH w:val="none"/><w:insideV w:val="none"/>'
                "</w:tblBorders>"
            ),
        )
        tbl.rows[0]._tr.get_or_add_trPr().append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))

        cell = tbl.rows[0].cells[0]

        tcPr = cell._tc.get_or_add_tcPr()
        tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="F1F5F9"/>'))
        tcPr.append(
            parse_xml(
                f'<w:tcBorders {nsdecls("w")}>'
                f'<w:left w:val="single" w:sz="24" w:color="0284C7"/>'
                f'<w:top w:val="none"/><w:right w:val="none"/><w:bottom w:val="none"/>'
                f"</w:tcBorders>"
            )
        )
        tcPr.append(
            parse_xml(
                f'<w:tcMar {nsdecls("w")}>'
                '<w:top w:w="100" w:type="dxa"/><w:bottom w:w="100" w:type="dxa"/>'
                '<w:left w:w="160" w:type="dxa"/><w:right w:w="140" w:type="dxa"/>'
                "</w:tcMar>"
            )
        )

        light_palette, fmt_badge, norm_fn, tok_fn = _resolve_syntax_highlighter()
        norm_lang = norm_fn(detected_lang)
        badge = fmt_badge(detected_lang)
        if badge:
            p_badge = cell.paragraphs[0]
            p_badge.style = "CodeBlock"
            p_badge.paragraph_format.space_before = Pt(0)
            p_badge.paragraph_format.space_after = Pt(2)
            r_badge = p_badge.add_run(badge)
            r_badge.font.name = "Consolas"
            r_badge.font.size = Pt(7.5)
            r_badge.bold = True
            r_badge.font.color.rgb = RGBColor(0x02, 0x84, 0xC7)
            p = cell.add_paragraph(style="CodeBlock")
        else:
            p = cell.paragraphs[0]
            p.style = "CodeBlock"

        # Emit colored Consolas runs per lexical token with xml:space="preserve" so indentation never collapses
        tokens = tok_fn(raw, norm_lang)
        for tok_type, tok_text in tokens:
            hex_rgb, is_bold, is_italic = light_palette.get(tok_type, light_palette["plain"])
            rgb = RGBColor.from_string(hex_rgb)
            parts = tok_text.split("\n")
            for idx_part, seg in enumerate(parts):
                safe_seg = _strip_xml_illegal_chars(seg)
                if safe_seg:
                    r = p.add_run(safe_seg)
                    r.font.name = "Consolas"
                    r.font.size = Pt(8.5)
                    r.font.color.rgb = rgb
                    r.bold = is_bold
                    r.italic = is_italic
                    for t_el in r._r.findall(qn("w:t")):
                        t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                if idx_part < len(parts) - 1:
                    p.add_run().add_break()

        if lst_labels and not bm_placed:
            add_bookmarks_to_paragraph(p, lst_labels, self._bookmark_state)

        self._has_body_content = True
        self._at_fresh_page = False

    def _add_caption_paragraph(
        self,
        cap_source: str,
        prefix_label: Optional[str] = None,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
        labels: Optional[List[str]] = None,
        keep_with_next: bool = False,
        seq_label: Optional[str] = None,
        seq_num: Optional[str] = None,
        short_caption: Optional[str] = None,
    ) -> None:
        p_cap = self.doc.add_paragraph(style="Caption")
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_after = Pt(8)
        p_cap.paragraph_format.widow_control = True
        p_cap.paragraph_format.keep_together = True
        if keep_with_next:
            p_cap.paragraph_format.keep_with_next = True

        # Emit genuine Word SEQ Figure / SEQ Table field codes so TOC \c "Figure"/"Table" never wipes LOF/LOT on open
        eff_seq_label = seq_label
        eff_seq_num = seq_num
        if not eff_seq_label and prefix_label:
            m_seq = re.match(r"^\s*(Figure|Table)\s+([A-Za-z0-9.]+)\s*:\s*$", prefix_label)
            if m_seq:
                eff_seq_label = m_seq.group(1)
                eff_seq_num = m_seq.group(2)

        if eff_seq_label and eff_seq_num:
            append_seq_caption_prefix(
                p_cap,
                eff_seq_label,
                eff_seq_num,
                font_name="Calibri",
                font_size_pt=9.5,
                color_rgb=(30, 58, 138),
                suffix=": ",
            )
        elif prefix_label:
            r_pre = p_cap.add_run(_strip_xml_illegal_chars(prefix_label))
            r_pre.bold = True
            r_pre.font.name = "Calibri"
            r_pre.font.size = Pt(9.5)
            r_pre.font.color.rgb = RGBColor(30, 58, 138)
        runs = parse_latex_to_runs(
            _strip_xml_illegal_chars(cap_source),
            bib_db=bib_db,
            cited_keys=cited_keys,
            label_map=label_map,
            nameref_map=nameref_map,
        )
        self._apply_runs(p_cap, runs, font_name="Calibri", font_size_pt=9.5, mono_size_pt=9.0, color_rgb=(71, 85, 105))
        if eff_seq_label in ("Figure", "Table") and eff_seq_num:
            short_src = short_caption if (short_caption and short_caption.strip()) else cap_source
            short_txt = clean_plain_text(short_src, bib_db, None, label_map, nameref_map)
            if short_txt:
                tc_list_id = "F" if eff_seq_label == "Figure" else "T"
                _append_tc_field(p_cap, f"{eff_seq_label} {eff_seq_num}: {short_txt}", tc_list_id, level=1)
        bm_labels = list(labels) if labels else []
        if eff_seq_label in ("Figure", "Table") and eff_seq_num:
            canon_bm = self._canonical_float_bookmark(eff_seq_label, eff_seq_num)
            if canon_bm and canon_bm not in bm_labels:
                bm_labels.append(canon_bm)
        if bm_labels:
            add_bookmarks_to_paragraph(p_cap, bm_labels, self._bookmark_state)
        self._has_body_content = True
        self._at_fresh_page = False

    def add_image(
        self,
        img_path: str,
        caption: Optional[str] = None,
        fig_num: Optional[str] = None,
        raw_caption: Optional[str] = None,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
        width_override_in: Optional[float] = None,
        labels: Optional[List[str]] = None,
        caption_prefix_override: Optional[str] = None,
        short_caption: Optional[str] = None,
    ) -> None:
        """Add an image with aspect-safe bounds, keep_with_next, widow_control, bookmarks, and styled caption."""
        cap_source = raw_caption if raw_caption is not None else caption
        prefix_lbl = caption_prefix_override if caption_prefix_override is not None else (f"Figure {fig_num}: " if fig_num else None)

        if not img_path or not os.path.exists(img_path):
            if cap_source:
                self._add_caption_paragraph(
                    cap_source,
                    prefix_label=prefix_lbl,
                    bib_db=bib_db,
                    cited_keys=cited_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    labels=labels,
                    short_caption=short_caption,
                )
            elif labels:
                p_bm = self.doc.add_paragraph(style="Caption")
                p_bm.paragraph_format.widow_control = True
                add_bookmarks_to_paragraph(p_bm, labels, self._bookmark_state)
            return

        p = self.doc.add_paragraph(style="Caption")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(8)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.widow_control = True

        avail_w = self._available_content_width_in()
        default_max_w = max(3.5, min(avail_w, 8.6 if self.is_landscape else 6.0))
        eff_override = None
        if width_override_in is not None:
            try:
                wf = float(width_override_in)
                if math.isfinite(wf) and wf > 0:
                    eff_override = max(0.25, min(avail_w, wf))
            except (TypeError, ValueError):
                eff_override = None
        max_w = eff_override if eff_override is not None else default_max_w
        max_h = 5.4 if self.is_landscape else 7.6
        if self._embed_picture_in_run(p.add_run(), img_path, max_w, max_h):
            self.images.append(img_path)
        self._has_body_content = True
        self._at_fresh_page = False

        if cap_source:
            self._add_caption_paragraph(
                cap_source,
                prefix_label=prefix_lbl,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
                labels=labels,
                short_caption=short_caption,
            )
        elif labels:
            add_bookmarks_to_paragraph(p, labels, self._bookmark_state)

    def add_tikz_diagram(
        self,
        tikz_block: Any,
        fig_num: Optional[str] = None,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
        labels: Optional[List[str]] = None,
        short_caption: Optional[str] = None,
    ) -> Optional[str]:
        """Render an inline `TikzBlock` (or raw TikZ code) to a 300-DPI PNG and embed cleanly into Word."""
        if isinstance(tikz_block, TikzBlock):
            code = tikz_block.code
            raw_cap = tikz_block.raw_caption or tikz_block.caption
            raw_short_cap = short_caption or tikz_block.raw_short_caption or tikz_block.short_caption or None
            eff_labels = list(labels) if labels is not None else list(tikz_block.labels)
            is_land = bool(tikz_block.is_landscape)
        else:
            code = str(tikz_block or "")
            raw_cap = ""
            raw_short_cap = short_caption
            eff_labels = list(labels or [])
            is_land = False

        if not code.strip():
            return None

        opened_land = False
        if is_land and not self.is_landscape:
            self.start_landscape()
            opened_land = True

        png_path = render_tikz_block(
            code,
            preamble_extras=self.tikz_preamble_extras,
            out_dir=self._cache_tmp.name,
            dpi=self.render_dpi,
            caption=clean_plain_text(raw_cap, bib_db, None, label_map, nameref_map) if raw_cap else "",
        )
        self.tikz_rendered += 1

        self.add_image(
            png_path,
            fig_num=fig_num if raw_cap else None,
            raw_caption=raw_cap if raw_cap else None,
            bib_db=bib_db,
            cited_keys=cited_keys,
            label_map=label_map,
            nameref_map=nameref_map,
            labels=eff_labels,
            short_caption=raw_short_cap,
        )

        if opened_land:
            self.end_landscape()
        return png_path

    def add_latex_figure(
        self,
        figure_block: str,
        fig_num: Optional[str] = None,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
        labels: Optional[List[str]] = None,
    ) -> None:
        """Parse and embed a LaTeX `figure` / `sidewaysfigure` block (with full subfigure & TikZ isolation)."""
        raw_cap = extract_latex_caption(figure_block)
        raw_short_cap = extract_latex_short_caption(figure_block) or None
        subfigs = extract_subfigures(figure_block)
        is_sideways = bool(re.search(r"\\begin\{sidewaysfigure\*?\}", figure_block))

        opened_land = False
        if is_sideways and not self.is_landscape:
            self.start_landscape()
            opened_land = True

        tikz_re = re.compile(r"\\begin\{(tikzpicture|pgfpicture|forest|circuitikz)\}.*?\\end\{\1\}", re.DOTALL)

        def _subfig_letter(idx0: int) -> str:
            nv = max(0, int(idx0)) + 1
            ch_l: List[str] = []
            while nv > 0:
                nv -= 1
                ch_l.append(chr(ord("a") + (nv % 26)))
                nv //= 26
            return "".join(reversed(ch_l))

        # Dispatch priority: (1) subfigure grid -> (2) pure TikZ figure -> (3) tcolorbox fallback -> (4) \includegraphics (+ trailing TikZ)
        if subfigs:
            for s_idx, sf in enumerate(subfigs):
                sub_letter = _subfig_letter(s_idx)
                img_path = self.resolve_figure_path(sf["image"], sf["inc_opts"]) if sf["image"] else None
                sub_cap = sf.get("raw_caption") or ""
                self.add_image(
                    img_path or "",
                    raw_caption=sub_cap if sub_cap else None,
                    caption_prefix_override=f"({sub_letter}) " if sub_cap else None,
                    bib_db=bib_db,
                    cited_keys=cited_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    labels=sf.get("labels"),
                )
            if raw_cap:
                self._add_caption_paragraph(
                    raw_cap,
                    prefix_label=f"Figure {fig_num}: " if fig_num else None,
                    bib_db=bib_db,
                    cited_keys=cited_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    labels=labels,
                    short_caption=raw_short_cap,
                )
            elif labels:
                p_bm = self.doc.add_paragraph(style="Caption")
                add_bookmarks_to_paragraph(p_bm, labels, self._bookmark_state)
            if opened_land:
                self.end_landscape()
            return

        inc_matches = list(re.finditer(r"\\includegraphics\*?(?:\[([^\]]*)\])?\{([^}]+)\}", figure_block))
        tikz_matches = list(tikz_re.finditer(figure_block))
        if not inc_matches and tikz_matches:
            for idx, tm in enumerate(tikz_matches):
                is_last = idx == len(tikz_matches) - 1
                tb = TikzBlock(
                    env=tm.group(1),
                    code=tm.group(0),
                    raw_caption=raw_cap if is_last else "",
                    raw_short_caption=(raw_short_cap or "") if is_last else "",
                    labels=list(labels or []) if is_last else [],
                    is_landscape=False,
                )
                self.add_tikz_diagram(
                    tb,
                    fig_num=fig_num if is_last else None,
                    bib_db=bib_db,
                    cited_keys=cited_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    labels=labels if is_last else None,
                    short_caption=raw_short_cap if is_last else None,
                )
            if opened_land:
                self.end_landscape()
            return

        if not inc_matches:
            if r"\begin{tcolorbox}" in figure_block:
                tc_m = re.search(r"\\begin\{tcolorbox\}.*?\\end\{tcolorbox\}", figure_block, re.DOTALL)
                tc_src = tc_m.group(0) if tc_m else figure_block
                self.add_callout_box(tc_src, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map, nameref_map=nameref_map)
                if raw_cap:
                    self._add_caption_paragraph(
                        raw_cap,
                        prefix_label=f"Figure {fig_num}: " if fig_num else None,
                        bib_db=bib_db,
                        cited_keys=cited_keys,
                        label_map=label_map,
                        nameref_map=nameref_map,
                        labels=labels,
                        short_caption=raw_short_cap,
                    )
            elif raw_cap:
                self.add_image(
                    "",
                    fig_num=fig_num,
                    raw_caption=raw_cap,
                    bib_db=bib_db,
                    cited_keys=cited_keys,
                    label_map=label_map,
                    nameref_map=nameref_map,
                    labels=labels,
                    short_caption=raw_short_cap,
                )
            if opened_land:
                self.end_landscape()
            return

        for idx, m in enumerate(inc_matches):
            inc_opts = m.group(1) or ""
            rel_img = m.group(2).strip()
            img_path = self.resolve_figure_path(rel_img, inc_opts)
            is_last = idx == len(inc_matches) - 1 and not tikz_matches
            show_cap = raw_cap if is_last else None
            self.add_image(
                img_path or "",
                fig_num=fig_num if show_cap else None,
                raw_caption=show_cap,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
                labels=labels if is_last else None,
                short_caption=raw_short_cap if show_cap else None,
            )

        for idx, tm in enumerate(tikz_matches):
            is_last = idx == len(tikz_matches) - 1
            tb = TikzBlock(
                env=tm.group(1),
                code=tm.group(0),
                raw_caption=raw_cap if is_last else "",
                raw_short_caption=(raw_short_cap or "") if is_last else "",
                labels=list(labels or []) if is_last else [],
                is_landscape=False,
            )
            self.add_tikz_diagram(
                tb,
                fig_num=fig_num if is_last else None,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
                labels=labels if is_last else None,
                short_caption=raw_short_cap if is_last else None,
            )

        if opened_land:
            self.end_landscape()

    def add_titlepage(
        self,
        titlepage_block: str,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Render a LaTeX `\\begin{titlepage}...\\end{titlepage}` block cleanly on page 1."""
        # Always suppress running header/footer on the title page via ISO/IEC 29500 <w:titlePg/>
        cur_sec = self.doc.sections[-1]
        cur_sec.different_first_page_header_footer = True
        _clear_header_or_footer_story(cur_sec.first_page_header)
        _clear_header_or_footer_story(cur_sec.first_page_footer)

        body = re.sub(r"^\s*\\begin\{titlepage\}", "", titlepage_block)
        body = re.sub(r"\\end\{titlepage\}\s*$", "", body)
        body = re.sub(r"\\begin\{center\}|\\end\{center\}", "", body)

        inc_m = re.search(r"\\includegraphics(?:\[([^\]]*)\])?\{([^}]+)\}", body)
        if inc_m:
            logo_path = self.resolve_figure_path(inc_m.group(2).strip(), inc_m.group(1) or "")
            if logo_path and os.path.isfile(logo_path):
                p_logo = self.doc.add_paragraph(style="Subtitle")
                p_logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_logo.paragraph_format.space_before = Pt(18)
                p_logo.paragraph_format.space_after = Pt(24)
                if self._embed_picture_in_run(p_logo.add_run(), logo_path, 2.4, 2.4):
                    self.images.append(logo_path)
            body = body[: inc_m.start()] + "\n" + body[inc_m.end() :]

        tab_pat = re.compile(r"\\begin\{tabular\*?\}.*?\\end\{tabular\*?\}", re.DOTALL)
        segments = []
        pos = 0
        for tm in tab_pat.finditer(body):
            if tm.start() > pos:
                segments.append(("text", body[pos : tm.start()]))
            segments.append(("tabular", tm.group(0)))
            pos = tm.end()
        if pos < len(body):
            segments.append(("text", body[pos:]))

        first_text = True
        for kind, seg in segments:
            if kind == "tabular":
                tb = parse_latex_table_block_rich(seg, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map, nameref_map=nameref_map)
                for row in tb.rows:
                    if isinstance(row, list):
                        line_txt = "  ".join(c[0] if isinstance(c, tuple) else str(c) for c in row)
                        self.add_paragraph(line_txt, style="Subtitle", alignment=WD_ALIGN_PARAGRAPH.CENTER, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map, nameref_map=nameref_map)
            else:
                for para in re.split(r"\n\s*\n", seg):
                    para = para.strip()
                    if not para:
                        continue
                    style_use = "Title" if (first_text or r"\MakeUppercase" in para) else "Subtitle"
                    plain_check = clean_plain_text(para, bib_db, None, label_map, nameref_map)
                    if not plain_check:
                        continue
                    self.add_paragraph(
                        para,
                        style=style_use,
                        alignment=WD_ALIGN_PARAGRAPH.CENTER,
                        bib_db=bib_db,
                        cited_keys=cited_keys,
                        label_map=label_map,
                        nameref_map=nameref_map,
                    )
                    first_text = False

        self.add_page_break()

    def add_nomenclature_table(
        self,
        entries: List[Tuple[str, str, str]],
        title: str = "Nomenclature",
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
        nameref_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Render collected `\\nomenclature` entries as a clean 2-column booktabs table."""
        self.add_heading(title, level=1)
        if not entries:
            return
        rows: List[Any] = [[("Symbol / Abbreviation", 1, 1), ("Definition", 1, 1)]]
        for _, sym, desc in entries:
            rows.append([(f"\\textbf{{{sym}}}", 1, 1), (desc, 1, 1)])
        self.add_table(
            None,
            rows,
            bib_db=bib_db,
            cited_keys=cited_keys,
            label_map=label_map,
            nameref_map=nameref_map,
            force_landscape=False,
        )

    @staticmethod
    def _canonical_float_bookmark(kind_label: str, num_str: str) -> str:
        """Return a deterministic Word bookmark name for a Figure/Table caption (e.g. `fig_2_1`, `tab_c_3`)."""
        prefix = "fig" if str(kind_label or "").strip().lower().startswith("fig") else "tab"
        raw = str(num_str or "").strip()
        raw = re.sub(r"^(?:figure|table|fig\.?|tab\.?)\s*", "", raw, flags=re.IGNORECASE).strip(" :")
        slug = re.sub(r"[^A-Za-z0-9]+", "_", raw.lower()).strip("_")
        return f"{prefix}_{slug}" if slug else ""

    @staticmethod
    def _append_pageref_field(paragraph, bookmark_name: str, cached_page: str, *, font_size_pt: float = 9.5) -> None:
        """Append a live ISO/IEC 29500 `<w:fldSimple w:instr=" PAGEREF ... \\h ">` field."""
        bm = _strip_xml_illegal_chars(bookmark_name).strip()
        if not bm:
            return
        fld = OxmlElement("w:fldSimple")
        fld.set(qn("w:instr"), f" PAGEREF {bm} \\h ")
        r = OxmlElement("w:r")
        rPr = OxmlElement("w:rPr")
        rf = OxmlElement("w:rFonts")
        rf.set(qn("w:ascii"), "Calibri")
        rf.set(qn("w:hAnsi"), "Calibri")
        rf.set(qn("w:cs"), "Calibri")
        rPr.append(rf)
        col = OxmlElement("w:color")
        col.set(qn("w:val"), "475569")
        rPr.append(col)
        sz_half = str(int(round(font_size_pt * 2)))
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), sz_half)
        rPr.append(sz)
        szCs = OxmlElement("w:szCs")
        szCs.set(qn("w:val"), sz_half)
        rPr.append(szCs)
        r.append(rPr)
        t = OxmlElement("w:t")
        t.text = _strip_xml_illegal_chars(cached_page).strip() or "\u2014"
        r.append(t)
        fld.append(r)
        paragraph._p.append(fld)

    @staticmethod
    def _append_internal_hyperlink_runs(
        paragraph,
        anchor: str,
        num_prefix: str,
        title_text: str,
        *,
        entry_pt: float = 9.5,
    ) -> None:
        """Append a clickable internal `<w:hyperlink w:anchor="...">` for an LOF/LOT row."""
        hl = OxmlElement("w:hyperlink")
        hl.set(qn("w:anchor"), anchor)
        hl.set(qn("w:history"), "1")
        sz_half = str(int(round(entry_pt * 2)))

        def _make_run(txt: str, *, bold: bool, hex_color: str) -> Any:
            r = OxmlElement("w:r")
            rPr = OxmlElement("w:rPr")
            rf = OxmlElement("w:rFonts")
            rf.set(qn("w:ascii"), "Calibri")
            rf.set(qn("w:hAnsi"), "Calibri")
            rf.set(qn("w:cs"), "Calibri")
            rPr.append(rf)
            if bold:
                rPr.append(OxmlElement("w:b"))
            c = OxmlElement("w:color")
            c.set(qn("w:val"), hex_color)
            rPr.append(c)
            sz = OxmlElement("w:sz")
            sz.set(qn("w:val"), sz_half)
            rPr.append(sz)
            szCs = OxmlElement("w:szCs")
            szCs.set(qn("w:val"), sz_half)
            rPr.append(szCs)
            u = OxmlElement("w:u")
            u.set(qn("w:val"), "none")
            rPr.append(u)
            r.append(rPr)
            t = OxmlElement("w:t")
            if txt and (txt[0].isspace() or txt[-1].isspace()):
                t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t.text = txt
            r.append(t)
            return r

        if num_prefix:
            lbl = num_prefix if num_prefix.endswith(":") else f"{num_prefix}:"
            hl.append(_make_run(f"{lbl} ", bold=True, hex_color="1E3A8A"))
        if title_text:
            hl.append(_make_run(title_text, bold=False, hex_color="1F2937"))
        paragraph._p.append(hl)

    def add_toc_section(
        self,
        title: str,
        entries: List[Dict[str, Any]],
        field_instr: Optional[str] = None,
        *,
        static_entries: bool = False,
    ) -> None:
        """Render Table of Contents (Word TOC field) or zero-reset PAGEREF-anchored List of Figures / Tables."""
        # Use outline-free `TOC Heading` so Word never pulls TOC/LOF/LOT titles into the TOC itself.
        try:
            p_head = self.doc.add_paragraph(style="TOC Heading")
            r_h = p_head.add_run(_strip_xml_illegal_chars(title))
            r_h.bold = True
            r_h.font.name = "Calibri"
            r_h.font.size = Pt(18.0)
            r_h.font.color.rgb = RGBColor(30, 58, 138)
            p_head.paragraph_format.keep_with_next = True
            p_head.paragraph_format.widow_control = True
        except KeyError:
            self.add_heading(title, level=1)
        enable_update_fields_on_open(self.doc)

        tl = title.lower()
        is_lof = "figure" in tl
        is_lot = ("table" in tl) and ("content" not in tl)
        is_float_section = (is_lof or is_lot) and field_instr is None

        if is_float_section:
            # Zero-reset Microsoft Word LOF/LOT: individual `<w:hyperlink>` + right-aligned dot-leader
            # `<w:tab/>` + live `<w:fldSimple w:instr=" PAGEREF ... \h ">` rows. Microsoft Word's
            # `<w:updateFields w:val="true"/>` updates every live page number on open without EVER
            # resetting, wiping, or replacing LOF/LOT entries with headings or "No entries found".
            if not entries:
                p = self.doc.add_paragraph(style="TOCEntry")
                pPr = p._p.get_or_add_pPr()
                pPr.append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))
                r_ph = p.add_run("No figures in this section." if is_lof else "No tables in this section.")
                r_ph.font.name = "Calibri"
                r_ph.font.size = Pt(10.0)
                r_ph.italic = True
                r_ph.font.color.rgb = RGBColor(100, 116, 139)
                self.add_page_break()
                return

            printable_width_dxa = self._available_content_width_dxa()
            kind_lbl = "Figure" if is_lof else "Table"
            for ent in entries:
                p = self.doc.add_paragraph(style="TOCEntry")
                pPr = p._p.get_or_add_pPr()
                if pPr.find(qn("w:widowControl")) is None:
                    pPr.append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))
                pPr.append(
                    parse_xml(
                        f'<w:tabs {nsdecls("w")}>'
                        f'<w:tab w:val="right" w:leader="dot" w:pos="{printable_width_dxa}"/>'
                        f"</w:tabs>"
                    )
                )
                p.paragraph_format.left_indent = Inches(0.85)
                p.paragraph_format.first_line_indent = Inches(-0.85)
                p.paragraph_format.space_before = Pt(3)
                p.paragraph_format.space_after = Pt(2)

                num = _strip_xml_illegal_chars(ent.get("number") or "").strip()
                txt = (
                    _strip_xml_illegal_chars(
                        ent.get("short_caption") or ent.get("title") or ent.get("caption") or ""
                    )
                    .replace("---", "—")
                    .replace("--", "–")
                    .strip()
                )
                page_str = _strip_xml_illegal_chars(ent.get("page") or "").strip()

                raw_bm = "" if static_entries else _strip_xml_illegal_chars(ent.get("bookmark") or "").strip()
                if not static_entries and not raw_bm:
                    raw_bm = self._canonical_float_bookmark(kind_lbl, num)
                bm_anchor = sanitize_bookmark_name(raw_bm) if raw_bm else ""

                if bm_anchor:
                    self._append_internal_hyperlink_runs(p, bm_anchor, num, txt, entry_pt=9.5)
                    r_tab = p.add_run("\t")
                    r_tab.font.name = "Calibri"
                    r_tab.font.size = Pt(9.5)
                    r_tab.font.color.rgb = RGBColor(148, 163, 184)
                    self._append_pageref_field(p, bm_anchor, page_str, font_size_pt=9.5)
                else:
                    if num:
                        rn = p.add_run(f"{num}: ")
                        rn.bold = True
                        rn.font.name = "Calibri"
                        rn.font.size = Pt(9.5)
                        rn.font.color.rgb = RGBColor(30, 58, 138)
                    rt = p.add_run(txt)
                    rt.font.name = "Calibri"
                    rt.font.size = Pt(9.5)
                    rt.font.color.rgb = RGBColor(31, 41, 55)
                    if page_str:
                        r_tab = p.add_run("\t")
                        r_tab.font.name = "Calibri"
                        r_tab.font.size = Pt(9.5)
                        r_pg = p.add_run(page_str)
                        r_pg.font.name = "Calibri"
                        r_pg.font.size = Pt(9.5)
                        r_pg.font.color.rgb = RGBColor(71, 85, 105)
            self.add_page_break()
            return

        if field_instr is None:
            field_instr = 'TOC \\o "1-3" \\h \\z \\u'

        if not entries:
            p = self.doc.add_paragraph(style="TOCEntry")
            pPr = p._p.get_or_add_pPr()
            pPr.append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))
            _append_fld_char(p, "begin", dirty=True)
            _append_instr_text(p, field_instr)
            _append_fld_char(p, "separate")
            r_ph = p.add_run("Right-click and select Update Field to populate page numbers.")
            r_ph.font.name = "Calibri"
            r_ph.font.size = Pt(10.0)
            r_ph.italic = True
            r_ph.font.color.rgb = RGBColor(100, 116, 139)
            _append_fld_char(p, "end")
            self.add_page_break()
            return

        printable_width_dxa = self._available_content_width_dxa()
        last_p = None
        for idx, ent in enumerate(entries):
            p = self.doc.add_paragraph(style="TOCEntry")
            pPr = p._p.get_or_add_pPr()
            if pPr.find(qn("w:widowControl")) is None:
                pPr.append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))
            # Genuine right-aligned dot-leader tab stop at printable page width
            pPr.append(
                parse_xml(
                    f'<w:tabs {nsdecls("w")}>'
                    f'<w:tab w:val="right" w:leader="dot" w:pos="{printable_width_dxa}"/>'
                    f"</w:tabs>"
                )
            )

            if idx == 0 and not static_entries:
                # dirty=False preserves crisp pre-populated short-caption dot-leader entries immediately on open
                _append_fld_char(p, "begin", dirty=False)
                _append_instr_text(p, field_instr)
                _append_fld_char(p, "separate")

            try:
                lvl = max(1, min(6, int(ent.get("level", "1")))) if ent.get("level") else 1
            except (TypeError, ValueError):
                lvl = 1
            num = _strip_xml_illegal_chars(ent.get("number") or "").strip()
            txt = (
                _strip_xml_illegal_chars(ent.get("short_caption") or ent.get("title") or ent.get("caption") or "")
                .replace("---", "—")
                .replace("--", "–")
                .strip()
            )
            page_str = _strip_xml_illegal_chars(ent.get("page") or "").strip()

            p.paragraph_format.right_indent = Inches(0.55)
            is_float_list = is_lof or is_lot or num.startswith(("Figure ", "Table "))
            if is_float_list:
                p.paragraph_format.left_indent = Inches(0.85)
                p.paragraph_format.first_line_indent = Inches(-0.85)
                p.paragraph_format.space_before = Pt(3)
                p.paragraph_format.space_after = Pt(2)
                entry_pt = 9.5
                txt_bold = False
                txt_color = RGBColor(31, 41, 55)
            elif lvl <= 1:
                p.paragraph_format.left_indent = Inches(0.30)
                p.paragraph_format.first_line_indent = Inches(-0.30)
                p.paragraph_format.space_before = Pt(6)
                p.paragraph_format.space_after = Pt(2)
                entry_pt = 10.0
                txt_bold = True
                txt_color = RGBColor(30, 58, 138)
            elif lvl == 2:
                p.paragraph_format.left_indent = Inches(0.47)
                p.paragraph_format.first_line_indent = Inches(-0.25)
                p.paragraph_format.space_before = Pt(2)
                p.paragraph_format.space_after = Pt(1.5)
                entry_pt = 10.0
                txt_bold = False
                txt_color = RGBColor(31, 41, 55)
            else:
                extra_indent = 0.22 * (lvl - 1)
                p.paragraph_format.left_indent = Inches(extra_indent + 0.25)
                p.paragraph_format.first_line_indent = Inches(-0.25)
                p.paragraph_format.space_before = Pt(1)
                p.paragraph_format.space_after = Pt(1)
                entry_pt = 9.5
                txt_bold = False
                txt_color = RGBColor(51, 65, 85)

            if num:
                rn = p.add_run(f"{num}   ")
                rn.bold = True if (is_float_list or lvl <= 1) else False
                rn.font.name = "Calibri"
                rn.font.size = Pt(entry_pt)
                rn.font.color.rgb = RGBColor(30, 58, 138)

            rt = p.add_run(txt)
            rt.bold = txt_bold
            rt.font.name = "Calibri"
            rt.font.size = Pt(entry_pt)
            rt.font.color.rgb = txt_color

            if page_str:
                r_tab = p.add_run("\t")
                r_tab.font.name = "Calibri"
                r_tab.font.size = Pt(entry_pt)
                r_pg = p.add_run(page_str)
                r_pg.bold = (lvl <= 1 and not is_float_list)
                r_pg.font.name = "Calibri"
                r_pg.font.size = Pt(entry_pt)
                r_pg.font.color.rgb = RGBColor(30, 58, 138) if (lvl <= 1 and not is_float_list) else RGBColor(71, 85, 105)

            last_p = p

        if last_p is not None and not static_entries:
            _append_fld_char(last_p, "end")

        self.add_page_break()

    def add_bibliography_section(
        self,
        keys: List[str],
        bib_db: Dict[str, Dict[str, str]],
        title: str = "References",
        level: int = 2,
    ) -> None:
        """Render a Harvard-sorted bibliography section using dedicated `Bibliography` style."""
        unique_keys = list(dict.fromkeys(k for k in keys if k))
        if not unique_keys:
            return
        self.add_heading(title, level=level)
        formatted = [format_bibliography_entry(k, bib_db) for k in unique_keys]
        formatted.sort(key=bibliography_sort_key)
        for ref_str in formatted:
            p = self.doc.add_paragraph(style="Bibliography")
            p.paragraph_format.widow_control = True
            r = p.add_run(_strip_xml_illegal_chars(ref_str))
            r.font.name = "Calibri"
            r.font.size = Pt(10.0)
            r.font.color.rgb = RGBColor(31, 41, 55)

    def save(self, out_path: str) -> None:
        """Save the document to file."""
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        self.doc.save(out_path)
