"""
Multi-Writer — Tabularium: Publication Multi-Tier Booktabs Table Exporter
==============================================================================
Module:       multi_writer.data_studio.table_exporter
Layer:        Data Studio — Tabularium
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib; `multi_writer.data_studio.xlsx_export`;
              optional `python-docx` for `.docx` export

Purpose:
    Converts `TabularDataset` tables into publication-grade multi-tier outputs
    across TeXAtelier LaTeX (`booktabs`/`threeparttable`/`longtable`),
    CodexPage ISO/IEC 29500 `.docx`, HTML5, VellumMark Markdown, CellMatrix
    `.xlsx`, and RFC-compliant `.csv`/`.tsv`, supporting merged header groups,
    panel banners, auto-bold best columns, row highlights, and table notes.

Security & Rootless Invariants:
    - Single-pass compiled-regex `escape_latex` avoids double-escaping;
      emits ISO/IEC 29500 fixed-layout DXA grids (`w:tblHeader`/`w:cantSplit`)
      and commits `.xlsx` outputs atomically via AnchorWAL.

Key Exports:
    - `TableFormatSpec`, `TableExporter`
"""

from __future__ import annotations

import csv
import html
import io
import math
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write, atomic_write_bytes
from .dataset import TabularDataset

_logger = get_logger("data_studio.table_exporter")

_NUMERIC_CELL_RE = re.compile(
    r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?%?$"
)

_SPREADSHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_SAFE_LABEL_RE = re.compile(r"[^A-Za-z0-9:._-]+")
_SAFE_LATEX_REF_RE = re.compile(
    r"\\(?:cite[pt]?|parencite|textcite|footcite|autocite|ref|eqref|pageref|autoref|cref|Cref|nameref)"
    r"(?:\[[^\[\]{}\\%^\r\n]*\]){0,2}\{[A-Za-z0-9_:.,;/\-\s]+\}"
)
_DANGEROUS_TEX_COLSPEC_CORE_ALTS = (
    r"write\s*18|write|immediate|openin|openout|closein|closeout|newwrite|newread|newhelp|"
    r"@@input|@input|@nameuse|@namedef|@iffileexists|@@end|makeatletter|makeatother|UseName|ExpandArgs|"
    r"NewEnvironmentCopy|RenewEnvironmentCopy|DeclareEnvironmentCopy|"
    r"csuse|csdef|csgdef|csedef|csxdef|csletcs|cslet|letcs|csundef|undef|"
    r"csappto|cseappto|csgappto|csxappto|cspreto|csepreto|csgpreto|csxpreto|"
    r"IfFileExists|InputIfFileExists|inputminted|inputfrom|subinputfrom|input|"
    r"includepdfmerge|includepdf|includestandalone|includeonly|includefrom|subincludefrom|include|"
    r"import|subimport|subfileinclude|subfile|externaldocument|"
    r"pgfplotstabletypeset|pgfplotstableread|pgfplotstablesave|tcbinputlisting|tcbverbatimwrite|tcboutputlisting|tcbwritetemp|"
    r"tcbuselibrary|tikzset|pgfplotsset|pgfkeysalso|pgfqkeysalso|pgfkeys|pgfqkeys|tcbsetforeverylayer|tcbset|"
    r"embedfile|textattachfile|attachfile|DTLloadrawdb|DTLloaddb|csvreader|csvautotabular|csvautolongtable|csvloop|"
    r"ExecuteMetaData|CatchFileBetweenTags|CatchFileEdef|CatchFileDef|"
    r"lstinputlisting|BVerbatimInput|LVerbatimInput|verbatimtabinput|verbatiminput|verbatimwrite|listinginput|VerbatimOut|"
    r"LoadClassWithOptions|LoadClass|filecontentsdef\*?|filecontentsoverwrite\*?|filecontents\*?|"
    r"directlua|luadirect|latelua|luaexec|luacode|luafunction|luabytecodecall|luabytecode|luadef|luaescapestring|"
    r"catcode|special|readline|read|ShellEscape|tikzexternalize|usetikzlibrary|usepgfplotslibrary|"
    r"csname|endcsname|expandafter|scantokens|"
    r"pdfprimitive|pdffilesize|pdffiledump|pdfmdfivesum|pdffilemoddate|pdfextension|pdffeedback|pdfobj|"
    r"pdf(?:annot|catalog|startlink|endlink|names|literal|trailer|ximage|refximage|xform|refxform|info|pageattr|pagesattr|pageresources|outline|dest|thread)|"
    r"ProvidesExplFile|ProvidesExplPackage|ProvidesExplClass|ExplSyntaxOn|ExplSyntaxOff|"
    r"_*(?:[A-Za-z@]+)(?:_+[A-Za-z@]+)*:[A-Za-z]*|"
    r"cs_[A-Za-z0-9_:]*|tex_[A-Za-z0-9_:]*|luatex_[A-Za-z0-9_:]*|sys_[A-Za-z0-9_:]*|"
    r"iow_[A-Za-z0-9_:]*|ior_[A-Za-z0-9_:]*|file_[A-Za-z0-9_:]*|"
    r"lua_now[A-Za-z0-9_:]*|lua_shipout[A-Za-z0-9_:]*|"
    r"def|edef|xdef|gdef|let|futurelet|usepackage|PassOptionsToPackage|PassOptionsToClass|"
    r"RequirePackageWithOptions|RequirePackage|documentclass"
)
_DANGEROUS_TEX_COLSPEC_RE = re.compile(
    r"\\((?:" + _DANGEROUS_TEX_COLSPEC_CORE_ALTS + r")(?![A-Za-z])"
    r"|(?:begin|end)\s*\{\s*(?:luacode|filecontentsdef|filecontentsoverwrite|filecontents|minted|VerbatimOut|verbatimwrite|"
    r"tcbverbatimwrite|tcboutputlisting|tcbwritetemp|tcblisting|"
    r"pycode|bashful|gnuplot|asy|sageblock|sagesilent|pyconsole|pyverbatim|"
    + _DANGEROUS_TEX_COLSPEC_CORE_ALTS
    + r"|[^}]*[@:\\][^}]*)\*?\s*\})",
    re.IGNORECASE,
)
_MAX_COLSPEC_REPEAT = 64
_MAX_COLSPEC_LEN = 1024
_SAFE_COLSPEC_ALLOWED_CHARS_RE = re.compile(r"^[A-Za-z0-9\s{}\[\]|!@><*.,:=+\-\\]+$")
_SAFE_COLSPEC_CMD_RE = re.compile(r"\\([A-Za-z@_:]+|.)")
_SAFE_COLSPEC_CMDS = frozenset({
    "raggedright", "raggedleft", "centering", "arraybackslash",
    "bfseries", "itshape", "ttfamily", "sffamily", "rmfamily",
    "normalfont", "footnotesize", "small", "scriptsize", "tiny", "normalsize",
    "textwidth", "linewidth", "columnwidth", "hsize", "paperwidth",
    "extracolsep", "fill", "hspace", "quad", "qquad", "enspace", "thinspace",
    "tabcolsep", "color", "rowcolor", "columncolor", "hfill",
})
_SAFE_TABLE_WIDTH_RE = re.compile(
    r"^(?:"
    r"(?:\d+(?:\.\d+)?)?\s*\\(?:textwidth|linewidth|columnwidth|hsize|paperwidth)"
    r"|\d+(?:\.\d+)?\s*(?:pt|mm|cm|in|em|ex|bp|pc|sp|dd|cc)"
    r")$"
)
_ALLOWED_FONT_SIZES = frozenset({
    "tiny", "scriptsize", "footnotesize", "small", "normalsize", "large",
})


def _strip_xml_ctrl(val: Any) -> str:
    """Removes XML 1.0 illegal control characters while preserving tabs and newlines."""
    if val is None:
        return ""
    return _XML_CTRL_RE.sub("", str(val))


def _safe_finite_int(raw: Any) -> Optional[int]:
    """Converts a finite non-boolean numeric value to int, returning None on NaN/Inf/invalid."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    try:
        fv = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(fv):
        return None
    try:
        return int(fv)
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass
class TableFormatSpec:
    """
    Structured multi-tier formatting specification for publication tables across
    LaTeX (``booktabs`` / ``tabularx`` / ``longtable`` / ``xltabular`` /
    ``landscape`` / ``threeparttable``), Word (``.docx``), HTML5, Markdown,
    and Excel (``.xlsx``).
    """

    header_groups: List[Tuple[str, int, int]] = field(default_factory=list)
    panels: List[Dict[str, Any]] = field(default_factory=list)
    bold_best_cols: Dict[str, str] = field(default_factory=dict)
    bold_cells: Set[Tuple[int, int]] = field(default_factory=set)
    italic_cells: Set[Tuple[int, int]] = field(default_factory=set)
    highlight_rows: List[int] = field(default_factory=list)
    highlight_color: str = "rowhl"
    midrules_after: List[int] = field(default_factory=list)
    table_notes: List[str] = field(default_factory=list)
    short_caption: str = ""
    caption: str = ""
    label: Optional[str] = None
    landscape: bool = False
    panel_scope_bold_best: bool = False
    # Thesis-grade LaTeX / multi-page / wrapping / multirow options
    table_env: str = "tabular"
    use_tabularx: bool = False
    use_longtable: bool = False
    col_spec: str = ""
    table_width: str = r"\textwidth"
    row_spans: List[Any] = field(default_factory=list)
    multirow_headers: bool = False
    preserve_latex_refs: bool = False
    font_size: str = ""
    tabcolsep_pt: Optional[float] = None
    arraystretch: Optional[float] = None
    use_threeparttable: bool = True
    fit_to_width: bool = False


class TableExporter:
    """Exports tabular datasets into publication-ready LaTeX, DOCX, HTML, Markdown, XLSX, CSV, and TSV formats."""

    # Single-pass replacement map + compiled alternation regex: sequential .replace()
    # calls would double-escape braces/backslashes introduced by \textbackslash{},
    # \textasciitilde{}, or \textasciicircum{} into invalid LaTeX like \textbackslash\{\}.
    _LATEX_SPECIAL_MAP = {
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
        "\u2264": r"$\le$",          # ≤
        "\u2265": r"$\ge$",          # ≥
        "\u2020": r"\textdagger{}",  # †
        "\u2021": r"\textdaggerdbl{}",  # ‡
        "\u00a7": r"\S{}",           # §
        "\u00b1": r"$\pm$",          # ±
        "\u00d7": r"$\times$",       # ×
        "\u2260": r"$\ne$",          # ≠
        "\u2248": r"$\approx$",      # ≈
        "\u0394": r"$\Delta$",       # Δ
        "\u03c3": r"$\sigma$",       # σ
        "\u03bc": r"$\mu$",          # μ
        "\u2192": r"$\to$",          # →
        "\u2229": r"$\cap$",         # ∩
    }
    _LATEX_ESCAPE_RE = re.compile(
        r"[\\&%$#_{}~^\u2264\u2265\u2020\u2021\u00a7\u00b1\u00d7\u2260\u2248\u0394\u03c3\u03bc\u2192\u2229]"
    )

    @staticmethod
    def escape_latex(text: str, *, preserve_latex_refs: bool = False) -> str:
        """
        Escapes LaTeX special characters and publication math/typographic Unicode
        symbols in a single pass. When ``preserve_latex_refs=True``, preserves
        validated ``\\cite{...}`` / ``\\ref{...}`` cross-references verbatim while
        escaping all surrounding text and blocking arbitrary TeX commands.
        """
        if text is None or text == "":
            return ""
        # Strip illegal control characters and flatten line breaks so cells cannot split tabular rows.
        s = _strip_xml_ctrl(text).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
        if not preserve_latex_refs or "\\" not in s:
            return TableExporter._LATEX_ESCAPE_RE.sub(
                lambda m: TableExporter._LATEX_SPECIAL_MAP[m.group(0)], s
            )

        parts: List[str] = []
        last = 0
        for m in _SAFE_LATEX_REF_RE.finditer(s):
            if m.start() > last:
                seg = s[last : m.start()]
                parts.append(
                    TableExporter._LATEX_ESCAPE_RE.sub(
                        lambda em: TableExporter._LATEX_SPECIAL_MAP[em.group(0)], seg
                    )
                )
            parts.append(m.group(0))
            last = m.end()
        if last < len(s):
            seg = s[last:]
            parts.append(
                TableExporter._LATEX_ESCAPE_RE.sub(
                    lambda em: TableExporter._LATEX_SPECIAL_MAP[em.group(0)], seg
                )
            )
        return "".join(parts)

    @staticmethod
    def _sanitize_latex_label(label: Optional[str], fallback: str = "tab:dataset") -> str:
        """Restricts LaTeX \\label keys to safe identifier characters, blocking command injection."""
        cleaned = _strip_xml_ctrl(label or "").replace("\r", "").replace("\n", "").strip()
        sanitized = _SAFE_LABEL_RE.sub("_", cleaned).strip("_")
        return sanitized or fallback

    @staticmethod
    def _validate_col_spec_repeats(spec: str) -> None:
        """Strictly cap total expanded TeX column count (including ``*{N}{...}`` and multi-col bodies) to ``<= 64``."""
        n = len(spec)

        def _find_close(open_idx: int, open_ch: str = "{", close_ch: str = "}") -> int:
            depth = 0
            for idx in range(open_idx, n):
                if spec[idx] == open_ch:
                    depth += 1
                elif spec[idx] == close_ch:
                    depth -= 1
                    if depth == 0:
                        return idx
            return -1

        def _skip_ws(idx: int, limit: int) -> int:
            while idx < limit and spec[idx].isspace():
                idx += 1
            return idx

        def _scan(start: int, end: int, mult_so_far: int) -> int:
            total_cols = 0
            i = start
            while i < end:
                ch = spec[i]
                if ch.isspace() or ch == "|":
                    i += 1
                    continue
                # Skip separator / pre- / post-column expressions @{...}, !{...}, >{...}, <{...}
                if ch in ("@", "!", ">", "<"):
                    j_sep = _skip_ws(i + 1, end)
                    if j_sep < end and spec[j_sep] == "{":
                        close_sep = _find_close(j_sep, "{", "}")
                        if close_sep != -1 and close_sep < end:
                            i = close_sep + 1
                            continue
                    i += 1
                    continue
                # Skip any standalone escaped macro token (e.g. \quad) without miscounting letters as columns
                if ch == "\\":
                    i += 1
                    if i < end and spec[i].isalpha():
                        while i < end and spec[i].isalpha():
                            i += 1
                    elif i < end:
                        i += 1
                    continue
                # Handle TeX *{N}{body} repetition counting ACTUAL expanded column tokens in body
                if ch == "*":
                    j = _skip_ws(i + 1, end)
                    if j >= end or spec[j] != "{":
                        raise ValueError(f"Malformed column repetition '*' in LaTeX col_spec: {spec!r}")
                    close_n = _find_close(j, "{", "}")
                    if close_n == -1 or close_n >= end:
                        raise ValueError(f"Unclosed column repetition count in LaTeX col_spec: {spec!r}")
                    raw_n = spec[j + 1 : close_n].strip()
                    if not raw_n.isdigit():
                        raise ValueError(f"Non-integer column repetition count '*{{{raw_n}}}' in col_spec: {spec!r}")
                    repeat_n = int(raw_n)
                    if repeat_n < 1 or repeat_n > _MAX_COLSPEC_REPEAT:
                        raise ValueError(
                            f"Column repetition count '*{{{repeat_n}}}' exceeds safe range [1, {_MAX_COLSPEC_REPEAT}]: {spec!r}"
                        )
                    k = _skip_ws(close_n + 1, end)
                    if k >= end or spec[k] != "{":
                        raise ValueError(f"Missing body for column repetition '*{{{repeat_n}}}' in col_spec: {spec!r}")
                    close_body = _find_close(k, "{", "}")
                    if close_body == -1 or close_body >= end:
                        raise ValueError(f"Unclosed body for column repetition '*{{{repeat_n}}}' in col_spec: {spec!r}")
                    nested_mult = mult_so_far * repeat_n
                    if nested_mult > _MAX_COLSPEC_REPEAT:
                        raise ValueError(
                            f"Nested column repetition product ({nested_mult}) exceeds safe cap ({_MAX_COLSPEC_REPEAT}): {spec!r}"
                        )
                    inner_cols = _scan(k + 1, close_body, nested_mult)
                    expanded = repeat_n * max(1, inner_cols)
                    total_cols += expanded
                    if total_cols * mult_so_far > _MAX_COLSPEC_REPEAT or total_cols > _MAX_COLSPEC_REPEAT:
                        raise ValueError(
                            f"Total expanded column count ({total_cols * mult_so_far}) exceeds safe cap "
                            f"({_MAX_COLSPEC_REPEAT}): {spec!r}"
                        )
                    i = close_body + 1
                    continue
                # Width-bearing / parameterized column types: p{...}, m{...}, b{...}, w{a}{w}, W{a}{w}, S[...], D{i}{o}{d}
                if ch in ("p", "m", "b"):
                    total_cols += 1
                    j_arg = _skip_ws(i + 1, end)
                    if j_arg < end and spec[j_arg] == "{":
                        close_arg = _find_close(j_arg, "{", "}")
                        i = (close_arg + 1) if (close_arg != -1 and close_arg < end) else (i + 1)
                    else:
                        i += 1
                elif ch in ("w", "W"):
                    total_cols += 1
                    cur = i + 1
                    for _ in range(2):
                        j_arg = _skip_ws(cur, end)
                        if j_arg < end and spec[j_arg] == "{":
                            close_arg = _find_close(j_arg, "{", "}")
                            if close_arg != -1 and close_arg < end:
                                cur = close_arg + 1
                                continue
                        break
                    i = cur
                elif ch == "D":
                    total_cols += 1
                    cur = i + 1
                    for _ in range(3):
                        j_arg = _skip_ws(cur, end)
                        if j_arg < end and spec[j_arg] == "{":
                            close_arg = _find_close(j_arg, "{", "}")
                            if close_arg != -1 and close_arg < end:
                                cur = close_arg + 1
                                continue
                        break
                    i = cur
                elif ch == "S":
                    total_cols += 1
                    j_opt = _skip_ws(i + 1, end)
                    if j_opt < end and spec[j_opt] == "[":
                        close_opt = _find_close(j_opt, "[", "]")
                        i = (close_opt + 1) if (close_opt != -1 and close_opt < end) else (i + 1)
                    else:
                        i += 1
                elif ch.isalpha():
                    # Standard single-letter column specifier (l, c, r, X, L, C, R, Y, etc.)
                    total_cols += 1
                    i += 1
                else:
                    i += 1

                if total_cols * mult_so_far > _MAX_COLSPEC_REPEAT or total_cols > _MAX_COLSPEC_REPEAT:
                    raise ValueError(
                        f"Total expanded column count ({total_cols * mult_so_far}) exceeds safe cap "
                        f"({_MAX_COLSPEC_REPEAT}): {spec!r}"
                    )
            return total_cols

        _scan(0, n, 1)

    @staticmethod
    def _sanitize_col_spec(col_spec: str) -> str:
        """Validates an explicit LaTeX column specification via primitive denylist, ``^^`` block, balanced delimiters, repeat cap, and strict allowlist."""
        raw = _strip_xml_ctrl(col_spec or "")
        if "\r" in raw or "\n" in raw:
            raise ValueError(f"Unsafe newline detected in col_spec: {col_spec!r}")
        clean = raw.strip()
        if not clean:
            return ""
        if len(clean) > _MAX_COLSPEC_LEN:
            raise ValueError(f"LaTeX col_spec exceeds safe length cap ({_MAX_COLSPEC_LEN} chars).")
        if "^^" in clean or "%" in clean or _DANGEROUS_TEX_COLSPEC_RE.search(clean):
            raise ValueError(f"Unsafe TeX command or caret escape detected in col_spec: {col_spec!r}")
        if not _SAFE_COLSPEC_ALLOWED_CHARS_RE.fullmatch(clean):
            raise ValueError(f"Disallowed character in LaTeX col_spec: {col_spec!r}")
        # Enforce strictly balanced braces and brackets (blocks brace breakout like 'l}\\@@input...')
        brace_depth = 0
        bracket_depth = 0
        for ch in clean:
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth < 0:
                    raise ValueError(f"Unbalanced closing brace in col_spec: {col_spec!r}")
            elif ch == "[":
                bracket_depth += 1
            elif ch == "]":
                bracket_depth -= 1
                if bracket_depth < 0:
                    raise ValueError(f"Unbalanced closing bracket in col_spec: {col_spec!r}")
        if brace_depth != 0 or bracket_depth != 0:
            raise ValueError(f"Unbalanced delimiters in col_spec: {col_spec!r}")
        for m in _SAFE_COLSPEC_CMD_RE.finditer(clean):
            if m.group(1) not in _SAFE_COLSPEC_CMDS:
                raise ValueError(f"Disallowed TeX macro '\\{m.group(1)}' in col_spec: {col_spec!r}")
        TableExporter._validate_col_spec_repeats(clean)
        return clean

    @staticmethod
    def _sanitize_table_width(table_width: str) -> str:
        """Validates LaTeX ``table_width`` against primitive denylist, ``^^`` block, and strict dimension allowlist."""
        raw = _strip_xml_ctrl(table_width or "")
        if "\r" in raw or "\n" in raw:
            raise ValueError(f"Unsafe newline detected in table_width: {table_width!r}")
        clean = raw.strip()
        if not clean:
            return r"\textwidth"
        if (
            "^^" in clean
            or "%" in clean
            or "{" in clean
            or "}" in clean
            or _DANGEROUS_TEX_COLSPEC_RE.search(clean)
            or not _SAFE_TABLE_WIDTH_RE.fullmatch(clean)
        ):
            raise ValueError(f"Unsafe or invalid TeX table_width: {table_width!r}")
        return clean

    @staticmethod
    def _guard_leading_bracket(cell_tex: str) -> str:
        """Wraps a leading '[' in '{[}' so TeX never parses it as a \\\\[...] skip dimension."""
        if cell_tex.startswith("["):
            return "{[}" + cell_tex[1:]
        return cell_tex

    @staticmethod
    def _sanitize_md_comment(text: str) -> str:
        """Neutralizes HTML comment breakout payloads (e.g., '---><script>') inside <!-- ... -->."""
        s = _strip_xml_ctrl(text).replace("\r", " ").replace("\n", " ")
        s = s.replace("<", "&lt;").replace(">", "&gt;")
        while "--" in s:
            s = s.replace("--", "-")
        return s.strip("-").strip()

    @staticmethod
    def _escape_md_html(text: str) -> str:
        """Escapes raw HTML angle brackets inside Markdown cells/notes to prevent XSS."""
        return _strip_xml_ctrl(text).replace("<", "&lt;").replace(">", "&gt;")

    @staticmethod
    def _normalize_row_spans(
        row_spans: Sequence[Any],
        num_rows: int,
        num_cols: int,
    ) -> Tuple[Dict[Tuple[int, int], int], Set[Tuple[int, int]]]:
        """
        Normalizes 0-indexed row-span specifications ``(row_idx, col_idx, span)`` or
        ``{"row": r, "col": c, "span": n}`` into:
          - ``start_map[(r, c)] = span`` (for ``span >= 2``)
          - ``covered_set`` of cells ``(r + k, c)`` covered by an active span.
        """
        start_map: Dict[Tuple[int, int], int] = {}
        covered: Set[Tuple[int, int]] = set()
        if not row_spans or num_rows <= 1 or num_cols <= 0:
            return start_map, covered

        entries: List[Tuple[int, int, int]] = []
        for item in row_spans:
            if isinstance(item, dict):
                r_raw = item.get("row", item.get("row_index"))
                c_raw = item.get("col", item.get("col_index"))
                s_raw = item.get("span", item.get("row_span", item.get("rows")))
            elif isinstance(item, (tuple, list)) and len(item) == 3:
                r_raw, c_raw, s_raw = item
            else:
                continue
            r_i = _safe_finite_int(r_raw)
            c_i = _safe_finite_int(c_raw)
            s_i = _safe_finite_int(s_raw)
            if r_i is None or c_i is None or s_i is None:
                continue
            if 0 <= r_i < num_rows and 0 <= c_i < num_cols and s_i >= 2:
                eff_span = min(s_i, num_rows - r_i)
                if eff_span >= 2:
                    entries.append((r_i, c_i, eff_span))

        entries.sort(key=lambda t: (t[1], t[0]))
        for r_i, c_i, eff_span in entries:
            coords = [(r_i + k, c_i) for k in range(eff_span)]
            if any(pt in start_map or pt in covered for pt in coords):
                continue
            start_map[(r_i, c_i)] = eff_span
            for pt in coords[1:]:
                covered.add(pt)
        return start_map, covered

    # ------------------------------------------------------------------
    # Shared Spec Normalization & Numeric Ranking Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_numeric(val: Any) -> Optional[float]:
        """Parses finite numeric values (including comma-grouped or %-suffixed numbers), rejecting bools/NaN/Inf."""
        if val is None or isinstance(val, bool):
            return None
        if isinstance(val, (int, float)):
            fv = float(val)
            return fv if math.isfinite(fv) else None
        s = str(val).strip()
        if not s or not _NUMERIC_CELL_RE.match(s):
            return None
        clean = s.rstrip("%").replace(",", "")
        try:
            fv = float(clean)
            return fv if math.isfinite(fv) else None
        except ValueError:
            return None

    @staticmethod
    def _normalize_header_groups(
        header_groups: Sequence[Tuple[str, int, int]],
        num_cols: int,
    ) -> List[Tuple[str, int, int]]:
        """Validates, sorts, and removes overlapping/out-of-bounds 1-indexed inclusive header groups."""
        if not header_groups or num_cols <= 0:
            return []
        candidates: List[Tuple[int, int, str]] = []
        for entry in header_groups:
            if not isinstance(entry, (tuple, list)) or len(entry) != 3:
                continue
            label_raw, start_raw, end_raw = entry
            start_col = _safe_finite_int(start_raw)
            end_col = _safe_finite_int(end_raw)
            if start_col is None or end_col is None:
                continue
            if start_col < 1 or end_col > num_cols or start_col > end_col:
                continue
            candidates.append((start_col, end_col, str(label_raw)))
        candidates.sort(key=lambda item: (item[0], item[1]))

        valid: List[Tuple[str, int, int]] = []
        occupied_until = 0
        for start_col, end_col, label_str in candidates:
            if start_col <= occupied_until:
                continue
            valid.append((label_str, start_col, end_col))
            occupied_until = end_col
        return valid

    @staticmethod
    def _build_super_header_cells(
        valid_groups: List[Tuple[str, int, int]],
        num_cols: int,
    ) -> List[Tuple[str, int, bool]]:
        """Expands valid 1-indexed groups into contiguous ``(label, colspan, is_group)`` cells spanning ``num_cols``."""
        cells: List[Tuple[str, int, bool]] = []
        col_cursor = 1
        for label_str, start_col, end_col in valid_groups:
            while col_cursor < start_col:
                cells.append(("", 1, False))
                col_cursor += 1
            span = end_col - start_col + 1
            cells.append((label_str, span, True))
            col_cursor = end_col + 1
        while col_cursor <= num_cols:
            cells.append(("", 1, False))
            col_cursor += 1
        return cells

    @staticmethod
    def _normalize_panels(
        panels: Sequence[Dict[str, Any]],
        num_rows: int,
    ) -> Dict[int, List[str]]:
        """Maps 0-indexed data row positions to ordered panel banner titles inserted before that row."""
        panel_map: Dict[int, List[str]] = {}
        for entry in panels or ():
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title", "")).strip()
            if not title:
                continue
            r_idx = _safe_finite_int(entry.get("row_index", 0))
            if r_idx is None:
                continue
            clamped = max(0, min(num_rows, r_idx))
            panel_map.setdefault(clamped, []).append(title)
        return panel_map

    @staticmethod
    def _normalize_highlight_rows(highlight_rows: Sequence[int], num_rows: int) -> Set[int]:
        out: Set[int] = set()
        for r in highlight_rows or ():
            idx = _safe_finite_int(r)
            if idx is not None and 0 <= idx < num_rows:
                out.add(idx)
        return out

    @classmethod
    def _resolve_bold_cells(
        cls,
        rows: List[List[Any]],
        target_cols: List[str],
        col_indices: List[int],
        spec: Optional[TableFormatSpec],
        panel_map: Optional[Dict[int, List[str]]] = None,
    ) -> Set[Tuple[int, int]]:
        """Computes the complete set of 0-indexed ``(row_idx, col_pos)`` cells to render bold."""
        bold_coords: Set[Tuple[int, int]] = set()
        if spec is None:
            return bold_coords

        num_rows = len(rows)
        num_cols = len(target_cols)

        for coord in spec.bold_cells or ():
            if isinstance(coord, (tuple, list)) and len(coord) == 2:
                r_i = _safe_finite_int(coord[0])
                c_i = _safe_finite_int(coord[1])
                if r_i is not None and c_i is not None and 0 <= r_i < num_rows and 0 <= c_i < num_cols:
                    bold_coords.add((r_i, c_i))

        if not spec.bold_best_cols or num_rows == 0:
            return bold_coords

        # Partition row indices either globally or per panel segment when panel_scope_bold_best=True
        segments: List[range]
        if spec.panel_scope_bold_best and panel_map:
            boundaries = sorted({b for b in panel_map.keys() if 0 <= b < num_rows})
            if not boundaries or boundaries[0] != 0:
                boundaries.insert(0, 0)
            boundaries.append(num_rows)
            segments = [range(boundaries[i], boundaries[i + 1]) for i in range(len(boundaries) - 1)]
        else:
            segments = [range(0, num_rows)]

        for col_name, direction in spec.bold_best_cols.items():
            if col_name not in target_cols:
                continue
            mode = str(direction or "").strip().lower()
            if mode not in ("max", "min"):
                continue
            c_pos = target_cols.index(col_name)
            ds_col_idx = col_indices[c_pos]

            for seg in segments:
                numeric_vals: List[Tuple[int, float]] = []
                for r_idx in seg:
                    row = rows[r_idx]
                    raw_val = row[ds_col_idx] if ds_col_idx < len(row) else None
                    parsed = cls._parse_numeric(raw_val)
                    if parsed is not None:
                        numeric_vals.append((r_idx, parsed))
                if not numeric_vals:
                    continue
                best_val = (
                    max(v for _, v in numeric_vals)
                    if mode == "max"
                    else min(v for _, v in numeric_vals)
                )
                for r_idx, v in numeric_vals:
                    if math.isclose(v, best_val, rel_tol=1e-12, abs_tol=1e-12):
                        bold_coords.add((r_idx, c_pos))

        return bold_coords

    @staticmethod
    def _col_alignment_code(dataset: TabularDataset, col_name: str) -> str:
        t = dataset.col_types.get(col_name, "text")
        if t == "numeric":
            return "r"
        if t in ("date", "boolean"):
            return "c"
        return "l"

    @staticmethod
    def _extract_target_slice(
        dataset: TabularDataset,
        max_rows: Optional[int],
        cols: Optional[List[str]],
    ) -> Tuple[List[str], List[int], List[List[Any]]]:
        if not dataset or not dataset.columns:
            return [], [], []
        target_cols = [c for c in (cols or dataset.columns) if c in dataset.columns]
        if not target_cols:
            return [], [], []
        col_indices = [dataset.columns.index(c) for c in target_cols]
        rows = dataset.rows[:max_rows] if max_rows is not None else list(dataset.rows)
        return target_cols, col_indices, rows

    @staticmethod
    def _cell_str(row: Sequence[Any], ds_col_idx: int) -> str:
        if ds_col_idx >= len(row) or row[ds_col_idx] is None:
            return ""
        return str(row[ds_col_idx])

    @staticmethod
    def _derive_short_heading(full_caption: str, max_chars: int = 120) -> str:
        clean = re.sub(r"\s+", " ", str(full_caption or "")).strip()
        if not clean:
            return ""
        first_sent = re.split(r"(?<=[.!?])\s+", clean, maxsplit=1)[0].strip()
        heading = first_sent.rstrip(".").strip() or clean
        if len(heading) > max_chars:
            cut = heading[:max_chars].rsplit(" ", 1)[0].strip()
            heading = (cut or heading[:max_chars]).rstrip(" ,;:-") + "..."
        return heading

    # ------------------------------------------------------------------
    # 1. GitHub-Flavored Markdown Export
    # ------------------------------------------------------------------

    @classmethod
    def to_markdown(
        cls,
        dataset: TabularDataset,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
        spec: Optional[TableFormatSpec] = None,
        caption: Optional[str] = None,
        short_caption: Optional[str] = None,
    ) -> str:
        """Generates a GitHub-Flavored Markdown pipe table with optional multi-tier & LOT caption metadata."""
        target_cols, col_indices, rows = cls._extract_target_slice(dataset, max_rows, cols)
        if not target_cols:
            return ""

        num_cols = len(target_cols)
        valid_groups = cls._normalize_header_groups(spec.header_groups, num_cols) if spec else []
        panel_map = cls._normalize_panels(spec.panels, len(rows)) if spec else {}
        bold_coords = cls._resolve_bold_cells(rows, target_cols, col_indices, spec, panel_map)
        hl_rows = cls._normalize_highlight_rows(spec.highlight_rows, len(rows)) if spec else set()

        eff_caption = (
            str(caption).strip()
            if caption is not None
            else (str(spec.caption).strip() if spec and spec.caption else "")
        )
        eff_short = (
            str(short_caption).strip()
            if short_caption is not None
            else (str(spec.short_caption).strip() if spec and spec.short_caption else "")
        )
        if not eff_short and eff_caption and (short_caption is not None or (spec is not None and bool(spec.caption))):
            eff_short = cls._derive_short_heading(eff_caption)

        prefix_lines: List[str] = []
        if eff_short:
            safe_lot = cls._sanitize_md_comment(eff_short)
            if safe_lot:
                prefix_lines.append(f"<!-- lot: {safe_lot} -->")
        if eff_caption:
            prefix_lines.append(f"*Table: {cls._escape_md_html(eff_caption).replace(chr(10), ' ')}*")
        if prefix_lines:
            prefix_lines.append("")
        if valid_groups:
            grp_desc = "; ".join(
                f"**{cls._escape_md_html(lbl)}** (cols {s}–{e})"
                if s != e
                else f"**{cls._escape_md_html(lbl)}** (col {s})"
                for lbl, s, e in valid_groups
            )
            prefix_lines.append(f"*Column Groups: {grp_desc}*")
            prefix_lines.append("")

        # Header row (flatten line breaks and escape pipes + raw HTML tags)
        headers = [
            cls._escape_md_html(c).replace("|", r"\|").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
            for c in target_cols
        ]
        header_line = "| " + " | ".join(headers) + " |"

        # Alignment delimiter row
        delimiters = []
        for c in target_cols:
            align = cls._col_alignment_code(dataset, c)
            if align == "r":
                delimiters.append("---:")
            elif align == "c":
                delimiters.append(":---:")
            else:
                delimiters.append(":---")
        delim_line = "| " + " | ".join(delimiters) + " |"

        # Data & panel banner rows
        data_lines: List[str] = []
        for r_idx, r in enumerate(rows):
            for p_title in panel_map.get(r_idx, ()):
                safe_title = (
                    cls._escape_md_html(p_title)
                    .replace("|", r"\|")
                    .replace("\r\n", " ")
                    .replace("\n", " ")
                    .replace("\r", " ")
                )
                panel_cells = [f"**{safe_title}**"] + [""] * (num_cols - 1)
                data_lines.append("| " + " | ".join(panel_cells) + " |")

            formatted_cells = []
            for c_pos, ds_idx in enumerate(col_indices):
                val_str = (
                    cls._escape_md_html(cls._cell_str(r, ds_idx))
                    .replace("|", r"\|")
                    .replace("\r\n", " ")
                    .replace("\n", " ")
                    .replace("\r", " ")
                )
                if (r_idx, c_pos) in bold_coords and val_str:
                    val_str = f"**{val_str}**"
                elif r_idx in hl_rows and c_pos == 0 and val_str and spec is not None:
                    val_str = f"**{val_str}**"
                formatted_cells.append(val_str)
            data_lines.append("| " + " | ".join(formatted_cells) + " |")

        for p_title in panel_map.get(len(rows), ()):
            safe_title = (
                cls._escape_md_html(p_title)
                .replace("|", r"\|")
                .replace("\r\n", " ")
                .replace("\n", " ")
                .replace("\r", " ")
            )
            panel_cells = [f"**{safe_title}**"] + [""] * (num_cols - 1)
            data_lines.append("| " + " | ".join(panel_cells) + " |")

        out = prefix_lines + [header_line, delim_line] + data_lines
        if max_rows is not None and len(dataset.rows) > max_rows:
            out.append(f"\n*Showing top {max_rows} of {len(dataset.rows):,} total rows.*")

        if spec and spec.table_notes:
            clean_notes = [str(n).strip() for n in spec.table_notes if str(n).strip()]
            if clean_notes:
                out.append("")
                for note in clean_notes:
                    safe_note = cls._escape_md_html(note).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
                    out.append(f"*{safe_note}*")

        return "\n".join(out)

    # ------------------------------------------------------------------
    # 2. Overleaf / LaTeX Booktabs & Threeparttable Export
    # ------------------------------------------------------------------

    @classmethod
    def to_latex(
        cls,
        dataset: TabularDataset,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
        caption: str = "Dataset Summary",
        label: str = "tab:dataset",
        use_booktabs: bool = True,
        center: bool = True,
        spec: Optional[TableFormatSpec] = None,
        short_caption: Optional[str] = None,
    ) -> str:
        """
        Generates a publication-ready Overleaf/LaTeX table environment.
        Supports ``booktabs`` (``\\toprule``, ``\\midrule``, ``\\bottomrule``,
        ``\\cmidrule(lr)``), optional List of Tables ``\\caption[Short Heading]{Full Detailed Caption}``,
        multi-tier ``\\multicolumn`` super-headers, multi-panel banners,
        ``bold_best_cols``/``bold_cells``, ``\\rowcolor{rowhl}`` row highlighting,
        and ``threeparttable`` ``tablenotes``.
        """
        target_cols, col_indices, rows = cls._extract_target_slice(dataset, max_rows, cols)
        if not target_cols:
            return ""

        num_cols = len(target_cols)
        valid_groups = cls._normalize_header_groups(spec.header_groups, num_cols) if spec else []
        panel_map = cls._normalize_panels(spec.panels, len(rows)) if spec else {}
        bold_coords = cls._resolve_bold_cells(rows, target_cols, col_indices, spec, panel_map)
        hl_rows = cls._normalize_highlight_rows(spec.highlight_rows, len(rows)) if spec else set()
        row_span_starts, row_span_covered = (
            cls._normalize_row_spans(spec.row_spans, len(rows), num_cols)
            if spec and spec.row_spans
            else ({}, set())
        )
        preserve_refs = bool(spec.preserve_latex_refs) if spec else False
        clean_notes = (
            [str(n).strip() for n in spec.table_notes if str(n).strip()]
            if spec and spec.table_notes
            else []
        )

        eff_caption = caption
        if spec and spec.caption and caption == "Dataset Summary":
            eff_caption = spec.caption
        eff_short = (
            str(short_caption).strip()
            if short_caption is not None
            else (str(spec.short_caption).strip() if spec and spec.short_caption else "")
        )
        eff_label_raw = label
        if spec and spec.label and label == "tab:dataset":
            eff_label_raw = spec.label
        eff_label = cls._sanitize_latex_label(eff_label_raw, fallback="tab:dataset")

        def _esc(val: str) -> str:
            return cls.escape_latex(val, preserve_latex_refs=preserve_refs)

        # Resolve LaTeX table environment (tabular / tabularx / longtable / xltabular)
        req_env = str(spec.table_env or "tabular").strip().lower() if spec else "tabular"
        custom_col_spec = cls._sanitize_col_spec(spec.col_spec) if (spec and spec.col_spec) else ""
        wants_longtable = bool(spec and (spec.use_longtable or req_env in ("longtable", "xltabular")))
        wants_tabularx = bool(
            spec and (spec.use_tabularx or req_env in ("tabularx", "xltabular") or ("X" in custom_col_spec))
        )
        if wants_longtable and wants_tabularx:
            env_name = "xltabular"
        elif wants_longtable:
            env_name = "longtable"
        elif wants_tabularx:
            env_name = "tabularx"
        else:
            env_name = "tabular"

        use_landscape = bool(spec and spec.landscape)
        use_tpt = bool(spec.use_threeparttable) if spec is not None else True
        table_width = cls._sanitize_table_width(spec.table_width) if (spec and spec.table_width) else r"\textwidth"

        # Resolve column specification
        if custom_col_spec:
            col_format = custom_col_spec
        elif env_name in ("tabularx", "xltabular"):
            col_specs: List[str] = []
            assigned_x = False
            for c_pos, c in enumerate(target_cols):
                align = cls._col_alignment_code(dataset, c)
                if align == "l":
                    ds_idx = col_indices[c_pos]
                    max_len = max([len(c)] + [len(cls._cell_str(r, ds_idx)) for r in rows])
                    if max_len > 24:
                        col_specs.append(r">{\raggedright\arraybackslash}X")
                        assigned_x = True
                    else:
                        col_specs.append("l")
                else:
                    col_specs.append(align)
            if not assigned_x and col_specs:
                col_specs[0] = r">{\raggedright\arraybackslash}X"
            col_format = " ".join(col_specs)
        else:
            col_format = "".join(cls._col_alignment_code(dataset, c) for c in target_cols)

        # Optional multi-tier super-header + \cmidrule(lr) (and optional \multirow unspanned headers)
        super_header_lines: List[str] = []
        multirow_hdr_cols: Set[int] = set()
        use_mr_headers = bool(spec and spec.multirow_headers and valid_groups)
        if valid_groups:
            super_cells = cls._build_super_header_cells(valid_groups, num_cols)
            tex_super_cells: List[str] = []
            col_cursor = 0
            for lbl_txt, span, is_grp in super_cells:
                if is_grp:
                    tex_super_cells.append(
                        f"\\multicolumn{{{span}}}{{c}}{{\\textbf{{{_esc(lbl_txt)}}}}}"
                    )
                elif use_mr_headers and col_cursor < num_cols:
                    multirow_hdr_cols.add(col_cursor)
                    tex_super_cells.append(
                        f"\\multirow{{2}}{{*}}{{\\textbf{{{_esc(target_cols[col_cursor])}}}}}"
                    )
                else:
                    tex_super_cells.append("")
                col_cursor += span
            super_header_lines.append("  " + " & ".join(tex_super_cells) + r" \\")
            if use_booktabs:
                cmid = " ".join(f"\\cmidrule(lr){{{s}-{e}}}" for _, s, e in valid_groups)
                super_header_lines.append(f"  {cmid}")
            else:
                clines = " ".join(f"\\cline{{{s}-{e}}}" for _, s, e in valid_groups)
                super_header_lines.append(f"  {clines}")

        # Column header row
        header_cells = [
            "" if c_pos in multirow_hdr_cols else f"\\textbf{{{_esc(c)}}}"
            for c_pos, c in enumerate(target_cols)
        ]
        header_row = "  " + " & ".join(header_cells) + r" \\"

        # Data & panel banner rows (with \multirow support & leading '[' guard)
        body_rows: List[str] = []
        rule_sep = r"  \midrule" if use_booktabs else r"  \hline"
        italic_coords = set(spec.italic_cells) if (spec and spec.italic_cells) else set()
        midrule_after_set = set(spec.midrules_after) if (spec and spec.midrules_after) else set()
        hl_col_safe = re.sub(r"[^A-Za-z0-9_-]", "", str(spec.highlight_color if spec else "rowhl") or "rowhl") or "rowhl"
        for r_idx, r in enumerate(rows):
            if r_idx in panel_map:
                for p_i, p_title in enumerate(panel_map[r_idx]):
                    if body_rows and (r_idx > 0 or p_i > 0):
                        body_rows.append(rule_sep)
                    body_rows.append(
                        f"  \\multicolumn{{{num_cols}}}{{l}}{{\\textbf{{{_esc(p_title)}}}}} \\\\"
                    )
                    body_rows.append(rule_sep)

            row_cells: List[str] = []
            for c_pos, ds_idx in enumerate(col_indices):
                if (r_idx, c_pos) in row_span_covered:
                    row_cells.append("")
                    continue
                escaped = _esc(cls._cell_str(r, ds_idx))
                if (r_idx, c_pos) in italic_coords and escaped:
                    escaped = f"\\textit{{{escaped}}}"
                if (r_idx, c_pos) in bold_coords and escaped:
                    escaped = f"\\textbf{{{escaped}}}"
                if (r_idx, c_pos) in row_span_starts:
                    span_n = row_span_starts[(r_idx, c_pos)]
                    escaped = f"\\multirow{{{span_n}}}{{*}}{{{escaped}}}"
                if c_pos == 0:
                    escaped = cls._guard_leading_bracket(escaped)
                row_cells.append(escaped)

            row_prefix = f"  \\rowcolor{{{hl_col_safe}}} " if r_idx in hl_rows else "  "
            body_rows.append(row_prefix + " & ".join(row_cells) + r" \\")
            if r_idx in midrule_after_set and r_idx + 1 < len(rows):
                body_rows.append(rule_sep)

        if len(rows) in panel_map:
            for p_title in panel_map[len(rows)]:
                if body_rows:
                    body_rows.append(rule_sep)
                body_rows.append(
                    f"  \\multicolumn{{{num_cols}}}{{l}}{{\\textbf{{{_esc(p_title)}}}}} \\\\"
                )

        # Optional body typography controls
        font_cmd = ""
        if spec and spec.font_size:
            fs_norm = str(spec.font_size).strip().lstrip("\\").lower()
            if fs_norm in _ALLOWED_FONT_SIZES:
                font_cmd = f"\\{fs_norm}"
        tabcolsep_cmd = ""
        if spec and spec.tabcolsep_pt is not None and not isinstance(spec.tabcolsep_pt, bool):
            try:
                tcs = float(spec.tabcolsep_pt)
                if math.isfinite(tcs) and 0.5 <= tcs <= 36.0:
                    tabcolsep_cmd = f"\\setlength{{\\tabcolsep}}{{{tcs:g}pt}}"
            except (TypeError, ValueError) as exc:
                log_suppressed(_logger, "Invalid tabcolsep_pt in TableFormatSpec ignored", exc)
        arraystretch_cmd = ""
        if spec and spec.arraystretch is not None and not isinstance(spec.arraystretch, bool):
            try:
                arr_s = float(spec.arraystretch)
                if math.isfinite(arr_s) and 0.5 <= arr_s <= 4.0:
                    arraystretch_cmd = f"\\renewcommand{{\\arraystretch}}{{{arr_s:g}}}"
            except (TypeError, ValueError) as exc:
                log_suppressed(_logger, "Invalid arraystretch in TableFormatSpec ignored", exc)

        # Assemble LaTeX environment
        lines: List[str] = []
        has_rich_pkg = bool(
            spec is not None
            and (
                clean_notes
                or hl_rows
                or valid_groups
                or panel_map
                or row_span_starts
                or multirow_hdr_cols
                or use_landscape
                or env_name != "tabular"
                or (spec.fit_to_width)
            )
        )
        if has_rich_pkg:
            req_pkgs = []
            if use_booktabs:
                req_pkgs.append(r"\usepackage{booktabs}")
            if env_name == "tabularx":
                req_pkgs.append(r"\usepackage{tabularx}")
            elif env_name == "longtable":
                req_pkgs.append(r"\usepackage{longtable}")
            elif env_name == "xltabular":
                req_pkgs.append(r"\usepackage{xltabular}")
            if use_landscape:
                req_pkgs.append(r"\usepackage{pdflscape}")
            if row_span_starts or multirow_hdr_cols:
                req_pkgs.append(r"\usepackage{multirow}")
            if clean_notes and use_tpt:
                req_pkgs.append(
                    r"\usepackage{threeparttablex}" if wants_longtable else r"\usepackage{threeparttable}"
                )
            if hl_rows:
                req_pkgs.append(r"\usepackage[table]{xcolor} (\definecolor{rowhl}{HTML}{E8F5E9})")
            if spec and spec.fit_to_width and not wants_longtable:
                req_pkgs.append(r"\usepackage{graphicx}")
            if req_pkgs:
                lines.append("% Required LaTeX packages: " + ", ".join(req_pkgs))

        if eff_short:
            escaped_short = _esc(eff_short).replace("[", "{[}").replace("]", "{]}")
            caption_cmd = f"\\caption[{escaped_short}]{{{_esc(eff_caption)}}}"
        else:
            caption_cmd = f"\\caption{{{_esc(eff_caption)}}}"

        if use_landscape:
            lines.append(r"\begin{landscape}")

        if wants_longtable:
            if font_cmd or tabcolsep_cmd or arraystretch_cmd:
                lines.append("{")
                if font_cmd:
                    lines.append(f"  {font_cmd}")
                if tabcolsep_cmd:
                    lines.append(f"  {tabcolsep_cmd}")
                if arraystretch_cmd:
                    lines.append(f"  {arraystretch_cmd}")
            if clean_notes and use_tpt:
                lines.append(r"\begin{ThreePartTable}")
                lines.append(r"  \begin{TableNotes}")
                lines.append(r"    \footnotesize")
                for note in clean_notes:
                    lines.append(f"    \\item {_esc(note)}")
                lines.append(r"  \end{TableNotes}")
            if env_name == "xltabular":
                lines.append(f"\\begin{{xltabular}}{{{table_width}}}{{{col_format}}}")
            else:
                lines.append(f"\\begin{{longtable}}{{{col_format}}}")
            lines.append(f"  {caption_cmd}")
            lines.append(f"  \\label{{{eff_label}}} \\\\")
            top_r = r"  \toprule" if use_booktabs else r"  \hline"
            mid_r = r"  \midrule" if use_booktabs else r"  \hline"
            bot_r = r"  \bottomrule" if use_booktabs else r"  \hline"
            lines.append(top_r)
            lines.extend(super_header_lines)
            lines.append(header_row)
            lines.append(mid_r)
            lines.append(r"  \endfirsthead")
            lines.append(f"  \\multicolumn{{{num_cols}}}{{l}}{{\\textit{{(continued)}}}} \\\\")
            lines.append(top_r)
            lines.extend(super_header_lines)
            lines.append(header_row)
            lines.append(mid_r)
            lines.append(r"  \endhead")
            lines.append(mid_r)
            lines.append(f"  \\multicolumn{{{num_cols}}}{{r}}{{\\textit{{Continued on next page}}}} \\\\")
            lines.append(r"  \endfoot")
            lines.append(bot_r)
            if clean_notes and use_tpt:
                lines.append(r"  \insertTableNotes")
            elif clean_notes:
                joined_notes = " ".join(_esc(n) for n in clean_notes)
                lines.append(f"  \\multicolumn{{{num_cols}}}{{l}}{{\\footnotesize {joined_notes}}} \\\\")
            lines.append(r"  \endlastfoot")
            lines.extend(body_rows)
            lines.append(f"\\end{{{env_name}}}")
            if clean_notes and use_tpt:
                lines.append(r"\end{ThreePartTable}")
            if font_cmd or tabcolsep_cmd or arraystretch_cmd:
                lines.append("}")
        else:
            lines.append(r"\begin{table}[htbp]")
            if center:
                lines.append(r"  \centering")
            if font_cmd:
                lines.append(f"  {font_cmd}")
            if tabcolsep_cmd:
                lines.append(f"  {tabcolsep_cmd}")
            if arraystretch_cmd:
                lines.append(f"  {arraystretch_cmd}")
            if clean_notes and use_tpt:
                lines.append(r"  \begin{threeparttable}")
            lines.append(f"  {caption_cmd}")
            lines.append(f"  \\label{{{eff_label}}}")
            use_fit = bool(spec and spec.fit_to_width)
            if use_fit:
                lines.append(r"  \resizebox{\ifdim\width>\linewidth\linewidth\else\width\fi}{!}{%")
            if env_name == "tabularx":
                lines.append(f"  \\begin{{tabularx}}{{{table_width}}}{{{col_format}}}")
            else:
                lines.append(f"  \\begin{{tabular}}{{{col_format}}}")

            if use_booktabs:
                lines.append(r"  \toprule")
                lines.extend(super_header_lines)
                lines.append(header_row)
                lines.append(r"  \midrule")
                lines.extend(body_rows)
                lines.append(r"  \bottomrule")
            else:
                lines.append(r"  \hline")
                lines.extend(super_header_lines)
                lines.append(header_row)
                lines.append(r"  \hline")
                lines.extend(body_rows)
                lines.append(r"  \hline")

            if env_name == "tabularx":
                lines.append(r"  \end{tabularx}")
            else:
                lines.append(r"  \end{tabular}")
            if use_fit:
                lines.append(r"  }")

            if clean_notes and use_tpt:
                lines.append(r"  \begin{tablenotes}")
                lines.append(r"    \footnotesize")
                for note in clean_notes:
                    lines.append(f"    \\item {_esc(note)}")
                lines.append(r"  \end{tablenotes}")
                lines.append(r"  \end{threeparttable}")
            elif clean_notes:
                lines.append(r"  \par\vspace{3pt}{\footnotesize")
                for note in clean_notes:
                    lines.append(f"    {_esc(note)}\\\\")
                lines.append(r"  }")
            elif max_rows is not None and len(dataset.rows) > max_rows:
                lines.append(
                    f"  \\\\[1ex] \\footnotesize{{Showing top {max_rows} of {len(dataset.rows):,} total rows.}}"
                )

            lines.append(r"\end{table}")

        if use_landscape:
            lines.append(r"\end{landscape}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 2b. Authoritative LaTeX Table Parser (`--from-tex` round-trip)
    # ------------------------------------------------------------------

    @classmethod
    def parse_latex_tables(cls, tex_text: str) -> List[Tuple[TabularDataset, TableFormatSpec]]:
        """
        Parse every table environment (`table`, `sidewaystable`, `longtable`, `xltabular`,
        and standalone `tabular`/`tabularx`) from a LaTeX `.tex` file into `(TabularDataset, TableFormatSpec)`
        pairs preserving real `\\caption[short]{full}`, `\\label`, `landscape`, environment type,
        `threeparttable`/`TableNotes` footnotes, and clean Unicode math symbols.
        """
        from multiwriter.parser.bib_resolver import extract_balanced_arg

        if not tex_text:
            return []

        # Strip unescaped % comments line-by-line
        clean_lines: List[str] = []
        for raw_ln in tex_text.splitlines():
            out_chars: List[str] = []
            esc = False
            for ch in raw_ln:
                if esc:
                    out_chars.append(ch)
                    esc = False
                    continue
                if ch == "\\":
                    out_chars.append(ch)
                    esc = True
                    continue
                if ch == "%":
                    break
                out_chars.append(ch)
            clean_lines.append("".join(out_chars))
        cleaned_tex = "\n".join(clean_lines)

        def _clean_cell_tex(raw: str) -> str:
            s = raw.strip()
            # Unwrap \multicolumn{N}{align}{body}, \multirow{N}{w}{body}, \makecell[...]{body}, \shortstack{body}
            for _ in range(4):
                changed = False
                m_mc = re.match(r"^\\multicolumn\s*\{[^}]*\}\s*\{[^}]*\}\s*\{", s)
                if m_mc:
                    inner, endp = extract_balanced_arg(s, m_mc.end() - 1)
                    if inner is not None and endp == len(s):
                        s = inner.strip()
                        changed = True
                m_mr = re.match(r"^\\multirow(?:\[[^\]]*\])?\s*\{[^}]*\}\s*\{[^}]*\}\s*\{", s)
                if m_mr:
                    inner, endp = extract_balanced_arg(s, m_mr.end() - 1)
                    if inner is not None and endp == len(s):
                        s = inner.strip()
                        changed = True
                m_mk = re.match(r"^\\(?:makecell|shortstack)(?:\[[^\]]*\])?\s*\{", s)
                if m_mk:
                    inner, endp = extract_balanced_arg(s, m_mk.end() - 1)
                    if inner is not None and endp == len(s):
                        s = inner.replace(r"\\", " ").strip()
                        changed = True
                if not changed:
                    break
            # Common math & typographic macros -> clean Unicode (so escape_latex roundtrips cleanly!)
            sym_repls = [
                (r"\pm", "\u00b1"), (r"\times", "\u00d7"), (r"\le", "\u2264"), (r"\leq", "\u2264"),
                (r"\ge", "\u2265"), (r"\geq", "\u2265"), (r"\neq", "\u2260"), (r"\ne", "\u2260"),
                (r"\approx", "\u2248"), (r"\Delta", "\u0394"), (r"\sigma", "\u03c3"), (r"\mu", "\u03bc"),
                (r"\to", "\u2192"), (r"\rightarrow", "\u2192"), (r"\cap", "\u2229"),
                (r"\dagger", "\u2020"), (r"\ddagger", "\u2021"), (r"\textdaggerdbl{}", "\u2021"),
                (r"\textdagger{}", "\u2020"), (r"\S~", "\u00a7 "), (r"\S{}", "\u00a7"), (r"\S ", "\u00a7 "),
                (r"\infty", "inf"), (r"\in", "in"), (r"\alpha", "alpha"), (r"\beta", "beta"),
                (r"\phi", "phi"), (r"\varphi", "phi"), (r"\Omega", "Omega"), (r"\epsilon", "eps"),
                (r"\varepsilon", "eps"), (r"\quad", " "), (r"\qquad", " "), (r"\,", " "),
                (r"\;", " "), (r"\left", ""), (r"\right", ""), (r"\displaystyle", ""),
            ]
            for old, new in sym_repls:
                s = re.sub(re.escape(old) + (r"(?![A-Za-z])" if old[-1].isalpha() else ""), new, s)
            # Unwrap \frac{A}{B} -> (A)/(B)
            for _ in range(4):
                mf = re.search(r"\\frac\s*\{", s)
                if not mf:
                    break
                num, p1 = extract_balanced_arg(s, mf.end() - 1)
                if num is None:
                    break
                while p1 < len(s) and s[p1].isspace():
                    p1 += 1
                den, p2 = extract_balanced_arg(s, p1) if p1 < len(s) and s[p1] == "{" else (None, p1)
                if den is None:
                    break
                s = s[: mf.start()] + f"({num})/({den})" + s[p2:]
            # Unwrap formatting commands
            for cmd in (
                "textbf", "textit", "emph", "texttt", "code", "textrm", "textsf",
                "text", "mathrm", "mathbf", "mathit", "mathcal", "mathbb", "operatorname",
                "mbox", "enquote", "url", "nolinkurl", "underline", "overline", "bar", "hat",
            ):
                pat_c = re.compile(r"\\" + cmd + r"\s*\{")
                for _ in range(12):
                    mc = pat_c.search(s)
                    if not mc:
                        break
                    inner, endp = extract_balanced_arg(s, mc.end() - 1)
                    if inner is None:
                        break
                    s = s[: mc.start()] + inner + s[endp:]
            # Strip size/style switch declarations
            s = re.sub(
                r"\\(?:tiny|scriptsize|footnotesize|small|normalsize|large|Large|bfseries|itshape|ttfamily|sffamily|rmfamily|centering|raggedright|raggedleft|noindent)\b",
                "",
                s,
            )
            # Replace \textcolor{c}{txt} -> txt and \href{u}{txt} -> txt
            for cmd2 in ("textcolor", "href"):
                pat2 = re.compile(r"\\" + cmd2 + r"\s*\{")
                for _ in range(8):
                    m2 = pat2.search(s)
                    if not m2:
                        break
                    _, p1 = extract_balanced_arg(s, m2.end() - 1)
                    if p1 is None:
                        break
                    while p1 < len(s) and s[p1].isspace():
                        p1 += 1
                    inner2, p2 = extract_balanced_arg(s, p1) if p1 < len(s) and s[p1] == "{" else (None, p1)
                    if inner2 is None:
                        break
                    s = s[: m2.start()] + inner2 + s[p2:]
            # Clean math $ and LaTeX escapes
            s = s.replace(r"\&", "&").replace(r"\%", "%").replace(r"\_", "_").replace(r"\#", "#")
            s = s.replace(r"\{", "{").replace(r"\}", "}").replace(r"\$", "$").replace("~", " ")
            s = s.replace("$", "").replace("---", "—").replace("--", "–")
            s = re.sub(r"\^\{([^}]*)\}", r"^\1", s)
            s = re.sub(r"_\{([^}]*)\}", r"_\1", s)
            s = s.replace("{", "").replace("}", "")
            s = re.sub(r"\s+", " ", s).strip()
            return s

        def _split_row_cells(row_str: str) -> List[str]:
            cells: List[str] = []
            buf: List[str] = []
            depth = 0
            esc = False
            for ch in row_str:
                if esc:
                    buf.append(ch)
                    esc = False
                    continue
                if ch == "\\":
                    buf.append(ch)
                    esc = True
                    continue
                if ch == "{":
                    depth += 1
                    buf.append(ch)
                elif ch == "}":
                    depth = max(0, depth - 1)
                    buf.append(ch)
                elif ch == "&" and depth == 0:
                    cells.append("".join(buf))
                    buf = []
                else:
                    buf.append(ch)
            cells.append("".join(buf))
            return cells

        def _split_unnested_rows(body_str: str) -> List[str]:
            rows_out: List[str] = []
            buf: List[str] = []
            depth = 0
            i = 0
            n = len(body_str)
            while i < n:
                ch = body_str[i]
                if ch == "{":
                    depth += 1
                    buf.append(ch)
                    i += 1
                elif ch == "}":
                    depth = max(0, depth - 1)
                    buf.append(ch)
                    i += 1
                elif ch == "\\" and i + 1 < n and body_str[i + 1] == "\\" and depth == 0:
                    rows_out.append("".join(buf))
                    buf = []
                    i += 2
                    if i < n and body_str[i] == "*":
                        i += 1
                    # Skip optional \\[0.3em]
                    if i < n and body_str[i] == "[":
                        cl = body_str.find("]", i)
                        if cl != -1:
                            i = cl + 1
                elif ch == "\\" and i + 1 < n and body_str[i + 1] in ("{", "}"):
                    buf.append(body_str[i : i + 2])
                    i += 2
                else:
                    buf.append(ch)
                    i += 1
            tail = "".join(buf).strip()
            if tail:
                rows_out.append(tail)
            return rows_out

        # Locate top-level table blocks in document order
        outer_pat = re.compile(
            r"\\begin\{(sidewaystable\*?|table\*?|longtable|xltabular)\}"
        )
        results: List[Tuple[TabularDataset, TableFormatSpec]] = []
        pos = 0
        # Track landscape ranges
        land_ranges: List[Tuple[int, int]] = []
        for lm in re.finditer(r"\\begin\{landscape\}(.*?)\\end\{landscape\}", cleaned_tex, flags=re.DOTALL):
            land_ranges.append((lm.start(), lm.end()))

        while True:
            m = outer_pat.search(cleaned_tex, pos)
            if not m:
                break
            env_tag = m.group(1)
            end_tok = f"\\end{{{env_tag}}}"
            end_idx = cleaned_tex.find(end_tok, m.end())
            if end_idx == -1:
                pos = m.end()
                continue
            chunk = cleaned_tex[m.start() : end_idx + len(end_tok)]
            chunk_start = m.start()
            pos = end_idx + len(end_tok)

            is_land = env_tag.startswith("sidewaystable") or any(
                ls <= chunk_start <= le for ls, le in land_ranges
            )

            # Extract \caption[short]{full}
            short_cap = ""
            full_cap = ""
            cm = re.search(r"\\caption\*?\s*", chunk)
            if cm:
                cpos = cm.end()
                if cpos < len(chunk) and chunk[cpos] == "[":
                    depth_b = 1
                    j = cpos + 1
                    while j < len(chunk) and depth_b > 0:
                        if chunk[j] == "[":
                            depth_b += 1
                        elif chunk[j] == "]":
                            depth_b -= 1
                        j += 1
                    short_cap = _clean_cell_tex(chunk[cpos + 1 : j - 1])
                    cpos = j
                    while cpos < len(chunk) and chunk[cpos].isspace():
                        cpos += 1
                if cpos < len(chunk) and chunk[cpos] == "{":
                    raw_fc, _ = extract_balanced_arg(chunk, cpos)
                    if raw_fc:
                        full_cap = _clean_cell_tex(raw_fc)

            # Extract \label{...}
            lbl_val: Optional[str] = None
            lm_lbl = re.search(r"\\label\s*\{([^}]+)\}", chunk)
            if lm_lbl:
                lbl_val = lm_lbl.group(1).strip()

            # Extract tablenotes / footnote lines
            notes: List[str] = []
            tn_m = re.search(r"\\begin\{(?:tablenotes|TableNotes)\}(.*?)\\end\{(?:tablenotes|TableNotes)\}", chunk, flags=re.DOTALL)
            if tn_m:
                for it_m in re.split(r"\\item(?:\[[^\]]*\])?", tn_m.group(1)):
                    nt = _clean_cell_tex(it_m)
                    if nt:
                        notes.append(nt)

            # Extract inner tabular/tabularx/longtable/xltabular body
            inner_env = env_tag
            inner_body = chunk
            for sub_env in ("xltabular", "longtable", "tabularx", "tabular"):
                sm = re.search(r"\\begin\{" + sub_env + r"\}", chunk)
                if sm:
                    inner_env = sub_env
                    se = chunk.rfind(f"\\end{{{sub_env}}}")
                    if se > sm.end():
                        body_after = chunk[sm.end() : se]
                        # Skip optional [pos], optional {width}, and required {colspec}
                        bpos = 0
                        while bpos < len(body_after) and body_after[bpos].isspace():
                            bpos += 1
                        if bpos < len(body_after) and body_after[bpos] == "[":
                            cl = body_after.find("]", bpos)
                            if cl != -1:
                                bpos = cl + 1
                        n_braces = 2 if sub_env in ("tabularx", "xltabular") else 1
                        for _ in range(n_braces):
                            while bpos < len(body_after) and body_after[bpos].isspace():
                                bpos += 1
                            if bpos < len(body_after) and body_after[bpos] == "{":
                                _, bpos = extract_balanced_arg(body_after, bpos)
                        inner_body = body_after[bpos:]
                        break

            # Strip longtable continuation headers/footers cleanly
            lt_body = inner_body
            if r"\endfirsthead" in lt_body:
                before_efh, after_efh = lt_body.split(r"\endfirsthead", 1)
                if r"\endlastfoot" in after_efh:
                    body_after_foot = after_efh.split(r"\endlastfoot", 1)[1]
                elif r"\endfoot" in after_efh:
                    body_after_foot = after_efh.split(r"\endfoot", 1)[1]
                elif r"\endhead" in after_efh:
                    body_after_foot = after_efh.split(r"\endhead", 1)[1]
                else:
                    body_after_foot = after_efh
                lt_body = before_efh + "\n\\midrule\n" + body_after_foot

            raw_rows = _split_unnested_rows(lt_body)
            parsed_rows: List[List[str]] = []
            parsed_bold: List[Set[int]] = []
            parsed_italic: List[Set[int]] = []
            parsed_hl_rows: List[int] = []
            parsed_hl_color: str = "rowhl"
            parsed_panels: List[Dict[str, Any]] = []
            parsed_midrules: List[int] = []
            for rr in raw_rows:
                raw_s = rr.strip()
                has_leading_mid = bool(re.match(r"^(?:\s*\\(?:addlinespace(?:\[[^\]]*\])?|cmidrule(?:\([^)]*\))?\{[^}]*\}))*\s*\\midrule\b", raw_s))
                rc_m = re.search(r"\\rowcolor(?:\[[^\]]*\])?\{([^}]+)\}", raw_s)
                is_row_hl = rc_m is not None
                if rc_m:
                    safe_c = re.sub(r"[^A-Za-z0-9_-]", "", rc_m.group(1).strip())
                    if safe_c:
                        parsed_hl_color = safe_c
                # Strip leading/trailing rules, rowcolor, caption, label, continued markers
                rt = re.sub(
                    r"\\(?:rowcolor(?:\[[^\]]*\])?\{[^}]*\}|toprule|midrule|bottomrule|hline|addlinespace(?:\[[^\]]*\])?|cmidrule(?:\([^)]*\))?\{[^}]*\}|cline\{[^}]*\}|caption\*?(?:\[[^\]]*\])?\{.*?\}|label\{[^}]*\})",
                    "",
                    raw_s,
                    flags=re.DOTALL,
                ).strip()
                if not rt or rt.startswith(r"\end") or "continued on next" in rt.lower() or "continued from previous" in rt.lower():
                    continue
                if "&" not in rt:
                    nc = _clean_cell_tex(rt)
                    if nc and nc.lower().startswith("note"):
                        notes.append(nc)
                    elif nc and rt.lstrip().startswith(r"\multicolumn") and len(parsed_rows) >= 1:
                        parsed_panels.append({"before_row": len(parsed_rows) - 1, "title": nc})
                    continue
                if has_leading_mid and len(parsed_rows) >= 2:
                    # Record midrule before this body row (i.e. after previous body row)
                    prev_body = len(parsed_rows) - 2
                    if prev_body >= 0 and prev_body not in parsed_midrules:
                        parsed_midrules.append(prev_body)
                raw_cells = _split_row_cells(rt)
                b_cols: Set[int] = set()
                i_cols: Set[int] = set()
                cells: List[str] = []
                for ci, rc_txt in enumerate(raw_cells):
                    if r"\textbf{" in rc_txt or r"\bfseries" in rc_txt:
                        b_cols.add(ci)
                    if r"\textit{" in rc_txt or r"\emph{" in rc_txt or r"\itshape" in rc_txt:
                        i_cols.add(ci)
                    cells.append(_clean_cell_tex(rc_txt))
                if any(cells):
                    if is_row_hl and len(parsed_rows) >= 1:
                        parsed_hl_rows.append(len(parsed_rows) - 1)
                    parsed_rows.append(cells)
                    parsed_bold.append(b_cols)
                    parsed_italic.append(i_cols)

            if not parsed_rows:
                continue

            max_cols = max(len(r) for r in parsed_rows)
            headers = parsed_rows[0] + [f"Col {k + 1}" for k in range(len(parsed_rows[0]), max_cols)]
            seen_h: Dict[str, int] = {}
            norm_headers: List[str] = []
            for hi, h in enumerate(headers):
                base_h = h.strip() or f"Col_{hi + 1}"
                if base_h in seen_h:
                    seen_h[base_h] += 1
                    norm_headers.append(f"{base_h} ({seen_h[base_h]})")
                else:
                    seen_h[base_h] = 1
                    norm_headers.append(base_h)
            data_rows = [
                (r + [""] * (max_cols - len(r)))[:max_cols]
                for r in parsed_rows[1:]
            ]
            body_bold_cells: Set[Tuple[int, int]] = set()
            body_italic_cells: Set[Tuple[int, int]] = set()
            for r_i in range(len(data_rows)):
                for bc in parsed_bold[r_i + 1]:
                    if bc < max_cols:
                        body_bold_cells.add((r_i, bc))
                for ic in parsed_italic[r_i + 1]:
                    if ic < max_cols:
                        body_italic_cells.add((r_i, ic))
            ds = TabularDataset(columns=norm_headers, rows=data_rows, name=lbl_val or "table")
            use_lt = inner_env in ("longtable", "xltabular") or len(data_rows) > 32
            use_tx = inner_env in ("tabularx", "xltabular")
            spec = TableFormatSpec(
                caption=full_cap or short_cap or (lbl_val or "Table"),
                short_caption=short_cap,
                label=lbl_val,
                landscape=is_land,
                table_env=inner_env if inner_env in ("tabular", "tabularx", "longtable", "xltabular") else "tabular",
                use_longtable=use_lt,
                use_tabularx=use_tx,
                table_notes=notes,
                use_threeparttable=bool(notes),
                fit_to_width=(not use_lt and max_cols >= 6),
                font_size="scriptsize" if max_cols >= 9 else ("footnotesize" if max_cols >= 6 else ""),
                tabcolsep_pt=3.0 if max_cols >= 9 else (4.0 if max_cols >= 6 else None),
                bold_cells=body_bold_cells,
                italic_cells=body_italic_cells,
                highlight_rows=parsed_hl_rows,
                highlight_color=parsed_hl_color,
                panels=parsed_panels,
                midrules_after=parsed_midrules,
            )
            results.append((ds, spec))

        return results

    @classmethod
    def to_latex_booktabs(
        cls,
        dataset: TabularDataset,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
        caption: str = "Dataset Summary",
        label: str = "tab:dataset",
        center: bool = True,
        spec: Optional[TableFormatSpec] = None,
    ) -> str:
        """Convenience alias for ``to_latex(..., use_booktabs=True)``."""
        return cls.to_latex(
            dataset,
            max_rows=max_rows,
            cols=cols,
            caption=caption,
            label=label,
            use_booktabs=True,
            center=center,
            spec=spec,
        )

    # ------------------------------------------------------------------
    # 3. Publication HTML5 Booktabs Export
    # ------------------------------------------------------------------

    @classmethod
    def to_html(
        cls,
        dataset: TabularDataset,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
        caption: str = "",
        spec: Optional[TableFormatSpec] = None,
        standalone: bool = False,
    ) -> str:
        """
        Generates a publication-grade HTML5 booktabs table supporting multi-tier
        ``<th colspan="...">`` header groups, ``#EDF2F7`` / ``#003366`` panel
        banners, ``<strong>`` bold winning cells, ``#E8F5E9`` highlighted rows,
        and ``<footer>`` table notes.
        """
        target_cols, col_indices, rows = cls._extract_target_slice(dataset, max_rows, cols)
        if not target_cols:
            return ""

        num_cols = len(target_cols)
        valid_groups = cls._normalize_header_groups(spec.header_groups, num_cols) if spec else []
        panel_map = cls._normalize_panels(spec.panels, len(rows)) if spec else {}
        bold_coords = cls._resolve_bold_cells(rows, target_cols, col_indices, spec, panel_map)
        hl_rows = cls._normalize_highlight_rows(spec.highlight_rows, len(rows)) if spec else set()
        row_span_starts, row_span_covered = (
            cls._normalize_row_spans(spec.row_spans, len(rows), num_cols)
            if spec and spec.row_spans
            else ({}, set())
        )
        clean_notes = (
            [str(n).strip() for n in spec.table_notes if str(n).strip()]
            if spec and spec.table_notes
            else []
        )
        eff_caption = caption or (spec.caption if spec and spec.caption else "")

        align_css = {"l": "left", "c": "center", "r": "right"}
        col_aligns = [align_css[cls._col_alignment_code(dataset, c)] for c in target_cols]

        parts: List[str] = ['<figure class="mw-booktabs-wrap">']
        parts.append(
            '<table class="mw-booktabs-table" '
            'style="border-collapse:collapse;width:100%;font-family:Calibri,Arial,sans-serif;'
            'border-top:2px solid #003366;border-bottom:2px solid #003366;">'
        )
        if eff_caption:
            parts.append(
                f'<caption style="caption-side:top;text-align:left;font-weight:600;'
                f'color:#003366;margin-bottom:6px;">{html.escape(eff_caption)}</caption>'
            )

        parts.append("<thead>")
        if valid_groups:
            super_cells = cls._build_super_header_cells(valid_groups, num_cols)
            th_cells: List[str] = []
            for lbl_txt, span, is_grp in super_cells:
                if is_grp:
                    th_cells.append(
                        f'<th colspan="{span}" class="mw-group-header" '
                        f'style="text-align:center;font-weight:700;padding:6px 8px;'
                        f'background:#003366;color:#FFFFFF;border-bottom:1px solid #CBD5E1;">'
                        f"{html.escape(lbl_txt)}</th>"
                    )
                else:
                    th_cells.append(
                        '<th class="mw-group-spacer" '
                        'style="background:#003366;color:#FFFFFF;padding:6px 8px;"></th>'
                    )
            parts.append('<tr class="mw-super-header-row">' + "".join(th_cells) + "</tr>")

        hdr_cells = [
            f'<th style="text-align:{col_aligns[i]};font-weight:700;padding:6px 8px;'
            f'background:#003366;color:#FFFFFF;border-bottom:1.5px solid #003366;">'
            f"{html.escape(col)}</th>"
            for i, col in enumerate(target_cols)
        ]
        parts.append('<tr class="mw-header-row">' + "".join(hdr_cells) + "</tr>")
        parts.append("</thead>")

        parts.append("<tbody>")
        for r_idx, r in enumerate(rows):
            for p_title in panel_map.get(r_idx, ()):
                parts.append(
                    f'<tr class="mw-panel-row" style="background:#EDF2F7;color:#003366;">'
                    f'<td colspan="{num_cols}" style="font-weight:700;padding:6px 8px;'
                    f'text-align:left;background:#EDF2F7;color:#003366;'
                    f'border-top:1px solid #003366;border-bottom:1px solid #CBD5E1;">'
                    f"{html.escape(p_title)}</td></tr>"
                )

            is_hl = r_idx in hl_rows
            bg_hex = "#E8F5E9" if is_hl else ("#F8FAFC" if r_idx % 2 == 1 else "#FFFFFF")
            row_cls = "mw-highlight-row" if is_hl else "mw-data-row"
            td_cells: List[str] = []
            for c_pos, ds_idx in enumerate(col_indices):
                if (r_idx, c_pos) in row_span_covered:
                    continue
                val_esc = html.escape(cls._cell_str(r, ds_idx))
                if (r_idx, c_pos) in bold_coords and val_esc:
                    val_esc = f"<strong>{val_esc}</strong>"
                rs_attr = (
                    f' rowspan="{row_span_starts[(r_idx, c_pos)]}"'
                    if (r_idx, c_pos) in row_span_starts
                    else ""
                )
                td_cells.append(
                    f'<td{rs_attr} style="text-align:{col_aligns[c_pos]};padding:5px 8px;'
                    f'border-bottom:1px solid #E2E8F0;background:{bg_hex};">{val_esc}</td>'
                )
            parts.append(f'<tr class="{row_cls}" style="background:{bg_hex};">' + "".join(td_cells) + "</tr>")

        for p_title in panel_map.get(len(rows), ()):
            parts.append(
                f'<tr class="mw-panel-row" style="background:#EDF2F7;color:#003366;">'
                f'<td colspan="{num_cols}" style="font-weight:700;padding:6px 8px;'
                f'text-align:left;background:#EDF2F7;color:#003366;'
                f'border-top:1px solid #003366;border-bottom:1px solid #CBD5E1;">'
                f"{html.escape(p_title)}</td></tr>"
            )

        parts.append("</tbody>")
        parts.append("</table>")

        if clean_notes:
            note_items = "".join(
                f'<p style="margin:2px 0;font-size:0.85em;font-style:italic;color:#475569;">'
                f"{html.escape(note)}</p>"
                for note in clean_notes
            )
            parts.append(f'<footer class="mw-table-notes">{note_items}</footer>')
        parts.append("</figure>")

        fragment = "\n".join(parts)
        if standalone:
            title_txt = html.escape(eff_caption or dataset.name or "Table")
            return (
                "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
                "<meta charset=\"utf-8\"/>\n"
                f"<title>{title_txt}</title>\n"
                "</head>\n<body>\n"
                f"{fragment}\n"
                "</body>\n</html>\n"
            )
        return fragment

    # ------------------------------------------------------------------
    # 4. Native Microsoft Word (.docx) Booktabs Table Export
    # ------------------------------------------------------------------

    @classmethod
    def to_docx_table(
        cls,
        dataset: TabularDataset,
        output_path: Optional[str] = None,
        spec: Optional[TableFormatSpec] = None,
        *,
        doc: Optional[Any] = None,
        caption: Optional[str] = None,
        short_caption: Optional[str] = None,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
    ) -> Union[str, bytes]:
        """
        Builds a publication-grade ISO/IEC 29500 booktabs Word ``.docx`` table
        with explicit DXA ``tblW``, ``tblLayout="fixed"``, ``tblGrid``, ``tcW``,
        ``w:tblHeader``, ``w:cantSplit``, ``header_groups`` (``<w:gridSpan>``),
        ``#EDF2F7`` / ``#003366`` panel banners, ``bold_best_cols`` / ``bold_cells``,
        ``#E8F5E9`` highlighted rows, and italic ``TableNote`` footnotes.

        Args:
            dataset: Source ``TabularDataset``.
            output_path: Optional destination ``.docx`` path (written atomically
                via ``atomic_write_bytes``). When ``None``, returns ``bytes``.
            spec: Optional ``TableFormatSpec``.
            doc: Optional existing ``python-docx`` ``Document`` to append into.
            caption: Optional table caption string.
            max_rows: Optional row limit.
            cols: Optional subset/ordering of column names.

        Returns:
            ``output_path`` (str) when ``output_path`` is provided, else raw
            ``.docx`` ``bytes``.
        """
        from docx import Document
        from docx.enum.section import WD_ORIENT
        from docx.enum.style import WD_STYLE_TYPE
        from docx.enum.table import WD_TABLE_ALIGNMENT
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn
        from docx.shared import Inches, Pt, RGBColor

        target_cols, col_indices, rows = cls._extract_target_slice(dataset, max_rows, cols)
        if not target_cols:
            raise ValueError("Cannot export empty dataset with zero columns to DOCX.")

        num_cols = len(target_cols)
        valid_groups = cls._normalize_header_groups(spec.header_groups, num_cols) if spec else []
        panel_map = cls._normalize_panels(spec.panels, len(rows)) if spec else {}
        bold_coords = cls._resolve_bold_cells(rows, target_cols, col_indices, spec, panel_map)
        hl_rows = cls._normalize_highlight_rows(spec.highlight_rows, len(rows)) if spec else set()
        row_span_starts, row_span_covered = (
            cls._normalize_row_spans(spec.row_spans, len(rows), num_cols)
            if spec and spec.row_spans
            else ({}, set())
        )
        clean_notes = (
            [_strip_xml_ctrl(n).strip() for n in spec.table_notes if _strip_xml_ctrl(n).strip()]
            if spec and spec.table_notes
            else []
        )
        eff_caption = _strip_xml_ctrl(
            caption if caption is not None else (spec.caption if spec and spec.caption else "")
        )
        eff_short = _strip_xml_ctrl(
            str(short_caption).strip()
            if short_caption is not None
            else (str(spec.short_caption).strip() if spec and spec.short_caption else "")
        )
        if not eff_short and eff_caption:
            eff_short = cls._derive_short_heading(eff_caption)
        use_landscape = bool((spec and spec.landscape) or num_cols >= 9)

        created_doc = doc is None
        if created_doc:
            doc = Document()
            sec = doc.sections[0]
            sec.top_margin = Inches(0.85)
            sec.bottom_margin = Inches(0.85)
            sec.left_margin = Inches(0.85)
            sec.right_margin = Inches(0.85)
            if use_landscape:
                sec.orientation = WD_ORIENT.LANDSCAPE
                if sec.page_width < sec.page_height:
                    sec.page_width, sec.page_height = sec.page_height, sec.page_width

        # Ensure dedicated TableNote style exists so footnotes never cause Normal-style drift
        try:
            _ = doc.styles["TableNote"]
        except KeyError:
            tn_style = doc.styles.add_style("TableNote", WD_STYLE_TYPE.PARAGRAPH)
            tn_style.font.name = "Calibri"
            tn_style.font.size = Pt(8.5)
            tn_style.font.italic = True
            tn_style.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

        # Compute exact positive DXA printable page width
        sec = doc.sections[-1]
        if sec.page_width and sec.left_margin is not None and sec.right_margin is not None:
            avail_dxa = max(4320, int(round((sec.page_width - sec.left_margin - sec.right_margin) / 635.0)))
        else:
            avail_dxa = 13536 if use_landscape else 9216

        # Optional caption with hidden native Word TC field (LOT short heading) + visible full caption
        if eff_caption or eff_short:
            try:
                p_cap = doc.add_paragraph(style="Caption")
            except KeyError:
                p_cap = doc.add_paragraph()
            p_cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_cap.paragraph_format.space_before = Pt(6)
            p_cap.paragraph_format.space_after = Pt(4)
            p_cap.paragraph_format.keep_with_next = True
            p_cap._p.get_or_add_pPr().append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))

            if eff_short:
                tc_escaped = eff_short.replace("\\", "\\\\").replace('"', '\\"')
                tc_instr = f'TC "{tc_escaped}" \\f T \\l "1"'
                tc_xml_txt = html.escape(tc_instr, quote=False)
                p_cap._p.append(
                    parse_xml(
                        f'<w:r {nsdecls("w")}><w:rPr><w:vanish/></w:rPr>'
                        f'<w:fldChar w:fldCharType="begin"/></w:r>'
                    )
                )
                p_cap._p.append(
                    parse_xml(
                        f'<w:r {nsdecls("w")}><w:rPr><w:vanish/></w:rPr>'
                        f'<w:instrText xml:space="preserve"> {tc_xml_txt} </w:instrText></w:r>'
                    )
                )
                p_cap._p.append(
                    parse_xml(
                        f'<w:r {nsdecls("w")}><w:rPr><w:vanish/></w:rPr>'
                        f'<w:fldChar w:fldCharType="end"/></w:r>'
                    )
                )
                # Ensure Word refreshes LOT fields automatically on open
                settings_el = doc.settings.element
                if settings_el.find(qn("w:updateFields")) is None:
                    settings_el.append(parse_xml(f'<w:updateFields {nsdecls("w")} w:val="true"/>'))

            run_cap = p_cap.add_run(str(eff_caption or eff_short))
            run_cap.bold = True
            run_cap.font.name = "Calibri"
            run_cap.font.size = Pt(9.5)
            run_cap.font.color.rgb = RGBColor(0x00, 0x33, 0x66)

        # Assemble logical table rows:
        # Each entry: (row_kind, cells_list)
        # row_kind in {"super_header", "header", "panel", "data"}
        logical_rows: List[Tuple[str, Any]] = []
        if valid_groups:
            logical_rows.append(("super_header", cls._build_super_header_cells(valid_groups, num_cols)))
        logical_rows.append(("header", list(target_cols)))

        for r_idx, r in enumerate(rows):
            for p_title in panel_map.get(r_idx, ()):
                logical_rows.append(("panel", p_title))
            row_vals = [cls._cell_str(r, ds_idx) for ds_idx in col_indices]
            logical_rows.append(("data", (r_idx, row_vals)))

        for p_title in panel_map.get(len(rows), ()):
            logical_rows.append(("panel", p_title))

        num_tbl_rows = len(logical_rows)

        # Compute proportional positive column widths in DXA summing identically to avail_dxa.
        # Dynamically lower per-column floor on ultra-wide tables (e.g. 40+ cols) so
        # num_cols * floor <= avail_dxa and no column can ever receive a negative width.
        col_weights: List[int] = []
        for c_pos, col_name in enumerate(target_cols):
            max_len = max(4, min(40, len(col_name)))
            ds_idx = col_indices[c_pos]
            for r in rows:
                max_len = max(max_len, min(40, len(cls._cell_str(r, ds_idx))))
            col_weights.append(max_len)

        min_floor = max(1, min(400, avail_dxa // max(1, num_cols)))
        pref_min = 650 if num_cols >= 8 else 800
        min_col_dxa = min(pref_min, avail_dxa // max(1, num_cols))
        min_col_dxa = max(min_floor, min_col_dxa) if min_floor * num_cols <= avail_dxa else min_floor
        total_weight = max(1, sum(col_weights))
        raw_dxa = [max(min_col_dxa, int(round((w / float(total_weight)) * avail_dxa))) for w in col_weights]
        scale = avail_dxa / float(max(1, sum(raw_dxa)))
        col_dxa = [max(min_floor, int(round(w * scale))) for w in raw_dxa]
        diff = avail_dxa - sum(col_dxa)
        if diff > 0:
            col_dxa[-1] += diff
        elif diff < 0:
            rem = -diff
            for idx in sorted(range(num_cols), key=lambda i: col_dxa[i], reverse=True):
                if rem <= 0:
                    break
                slack = col_dxa[idx] - min_floor
                if slack > 0:
                    take = min(slack, rem)
                    col_dxa[idx] -= take
                    rem -= take
            for idx in range(num_cols - 1, -1, -1):
                if rem <= 0:
                    break
                slack = col_dxa[idx] - 1
                if slack > 0:
                    take = min(slack, rem)
                    col_dxa[idx] -= take
                    rem -= take

        tbl = doc.add_table(rows=num_tbl_rows, cols=num_cols)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        tbl.autofit = False

        # Set tblW, tblLayout=fixed, booktabs tblBorders, and tblCellMar on tblPr
        tblPr = tbl._tbl.tblPr
        for old_tag in ("w:tblW", "w:tblLayout", "w:tblBorders", "w:tblCellMar"):
            old_el = tblPr.find(qn(old_tag))
            if old_el is not None:
                tblPr.remove(old_el)

        tblPr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{avail_dxa}" w:type="dxa"/>'))
        tblPr.append(parse_xml(f'<w:tblLayout {nsdecls("w")} w:type="fixed"/>'))
        tblPr.append(
            parse_xml(
                f"""
                <w:tblBorders {nsdecls("w")}>
                    <w:top w:val="single" w:sz="12" w:space="0" w:color="003366"/>
                    <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>
                    <w:bottom w:val="single" w:sz="12" w:space="0" w:color="003366"/>
                    <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>
                    <w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>
                    <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>
                </w:tblBorders>
                """
            )
        )
        pad_lr = "80" if num_cols >= 8 else "110"
        tblPr.append(
            parse_xml(
                f"""
                <w:tblCellMar {nsdecls("w")}>
                    <w:top w:w="70" w:type="dxa"/>
                    <w:bottom w:w="70" w:type="dxa"/>
                    <w:left w:w="{pad_lr}" w:type="dxa"/>
                    <w:right w:w="{pad_lr}" w:type="dxa"/>
                </w:tblCellMar>
                """
            )
        )

        # Sync <w:tblGrid>/<w:gridCol> widths
        grid_cols = tbl._tbl.tblGrid.findall(qn("w:gridCol"))
        for i, w_dxa in enumerate(col_dxa):
            if i < len(grid_cols):
                grid_cols[i].set(qn("w:w"), str(w_dxa))

        body_pt = 7.5 if num_cols >= 10 else (8.5 if num_cols >= 7 else 9.0)
        align_map = {
            "l": WD_ALIGN_PARAGRAPH.LEFT,
            "c": WD_ALIGN_PARAGRAPH.CENTER,
            "r": WD_ALIGN_PARAGRAPH.RIGHT,
        }
        col_aligns = [align_map[cls._col_alignment_code(dataset, c)] for c in target_cols]

        def _set_cell_props(
            cell: Any,
            width_dxa: int,
            fill_hex: Optional[str],
            *,
            bottom_border: Optional[Tuple[str, str]] = None,
            top_border: Optional[Tuple[str, str]] = None,
        ) -> None:
            tcPr = cell._tc.get_or_add_tcPr()
            old_w = tcPr.find(qn("w:tcW"))
            if old_w is not None:
                tcPr.remove(old_w)
            tcPr.append(parse_xml(f'<w:tcW {nsdecls("w")} w:w="{width_dxa}" w:type="dxa"/>'))
            if fill_hex and fill_hex != "FFFFFF":
                old_shd = tcPr.find(qn("w:shd"))
                if old_shd is not None:
                    tcPr.remove(old_shd)
                tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>'))
            tcPr.append(parse_xml(f'<w:vAlign {nsdecls("w")} w:val="center"/>'))
            if bottom_border or top_border:
                bdr_parts = []
                if top_border:
                    bdr_parts.append(
                        f'<w:top w:val="single" w:sz="{top_border[0]}" w:space="0" w:color="{top_border[1]}"/>'
                    )
                if bottom_border:
                    bdr_parts.append(
                        f'<w:bottom w:val="single" w:sz="{bottom_border[0]}" w:space="0" w:color="{bottom_border[1]}"/>'
                    )
                tcPr.append(parse_xml(f'<w:tcBorders {nsdecls("w")}>{"".join(bdr_parts)}</w:tcBorders>'))

        def _write_cell_text(
            cell: Any,
            text: str,
            *,
            alignment: Any,
            bold: bool,
            color_rgb: Tuple[int, int, int],
            size_pt: float,
        ) -> None:
            p = cell.paragraphs[0]
            p.alignment = alignment
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.1
            run = p.add_run(_strip_xml_ctrl(text))
            run.bold = bold
            run.font.name = "Calibri"
            run.font.size = Pt(size_pt)
            run.font.color.rgb = RGBColor(*color_rgb)

        # Populate rows
        for tr_idx, (kind, payload) in enumerate(logical_rows):
            row_obj = tbl.rows[tr_idx]
            trPr = row_obj._tr.get_or_add_trPr()
            trPr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
            if kind in ("super_header", "header"):
                trPr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))

            if kind == "super_header":
                col_cursor = 0
                for lbl_txt, span, is_grp in payload:
                    start_cell = row_obj.cells[col_cursor]
                    if span > 1:
                        end_cell = row_obj.cells[min(num_cols - 1, col_cursor + span - 1)]
                        start_cell.merge(end_cell)
                    span_dxa = sum(col_dxa[col_cursor : col_cursor + span])
                    _set_cell_props(
                        start_cell,
                        span_dxa,
                        "003366",
                        bottom_border=("6", "CBD5E1") if is_grp else None,
                    )
                    _write_cell_text(
                        start_cell,
                        lbl_txt,
                        alignment=WD_ALIGN_PARAGRAPH.CENTER,
                        bold=True,
                        color_rgb=(255, 255, 255),
                        size_pt=body_pt,
                    )
                    col_cursor += span

            elif kind == "header":
                for c_pos, col_name in enumerate(payload):
                    cell = row_obj.cells[c_pos]
                    _set_cell_props(
                        cell,
                        col_dxa[c_pos],
                        "003366",
                        bottom_border=("8", "003366"),
                    )
                    _write_cell_text(
                        cell,
                        col_name,
                        alignment=col_aligns[c_pos],
                        bold=True,
                        color_rgb=(255, 255, 255),
                        size_pt=body_pt,
                    )

            elif kind == "panel":
                start_cell = row_obj.cells[0]
                if num_cols > 1:
                    start_cell.merge(row_obj.cells[num_cols - 1])
                _set_cell_props(
                    start_cell,
                    avail_dxa,
                    "EDF2F7",
                    top_border=("6", "003366"),
                    bottom_border=("6", "CBD5E1"),
                )
                _write_cell_text(
                    start_cell,
                    str(payload),
                    alignment=WD_ALIGN_PARAGRAPH.LEFT,
                    bold=True,
                    color_rgb=(0x00, 0x33, 0x66),
                    size_pt=body_pt,
                )

            else:
                r_idx, row_vals = payload
                is_hl = r_idx in hl_rows
                fill_hex = "E8F5E9" if is_hl else ("F8FAFC" if r_idx % 2 == 1 else "FFFFFF")
                for c_pos, cell_txt in enumerate(row_vals):
                    cell = row_obj.cells[c_pos]
                    _set_cell_props(cell, col_dxa[c_pos], fill_hex)
                    if (r_idx, c_pos) in row_span_starts:
                        cell._tc.get_or_add_tcPr().append(
                            parse_xml(f'<w:vMerge {nsdecls("w")} w:val="restart"/>')
                        )
                    elif (r_idx, c_pos) in row_span_covered:
                        cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:vMerge {nsdecls("w")}/>'))
                        continue
                    _write_cell_text(
                        cell,
                        cell_txt,
                        alignment=col_aligns[c_pos],
                        bold=((r_idx, c_pos) in bold_coords),
                        color_rgb=(0x1F, 0x29, 0x37),
                        size_pt=body_pt,
                    )

        # Render italic TableNote footnotes below the table
        if clean_notes:
            for note in clean_notes:
                p_fn = doc.add_paragraph(style="TableNote")
                p_fn.paragraph_format.space_before = Pt(2)
                p_fn.paragraph_format.space_after = Pt(2)
                p_fn._p.get_or_add_pPr().append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))
                r_fn = p_fn.add_run(note)
                r_fn.italic = True
                r_fn.font.name = "Calibri"
                r_fn.font.size = Pt(8.5)
                r_fn.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

        buf = io.BytesIO()
        doc.save(buf)
        raw_bytes = buf.getvalue()

        if output_path:
            out_abs = os.path.abspath(output_path)
            parent = os.path.dirname(out_abs)
            if parent:
                os.makedirs(parent, exist_ok=True)
            atomic_write_bytes(output_path, raw_bytes)
            return output_path
        return raw_bytes

    # ------------------------------------------------------------------
    # 5. Native Excel (.xlsx) Export via XlsxExporter
    # ------------------------------------------------------------------

    @staticmethod
    def _col_idx_to_excel_letters(col_idx: int) -> str:
        chars: List[str] = []
        n = int(col_idx) + 1
        while n > 0:
            n, rem = divmod(n - 1, 26)
            chars.append(chr(65 + rem))
        return "".join(reversed(chars))

    @classmethod
    def _apply_rich_xlsx_styling(
        cls,
        xlsx_path: str,
        *,
        num_cols: int,
        super_header_excel_row: Optional[int],
        col_header_excel_row: int,
        panel_excel_rows: Set[int],
        highlight_excel_rows: Set[int],
        bold_excel_cells: Set[Tuple[int, int]],
        note_excel_rows: Set[int],
        merge_ranges: List[str],
    ) -> None:
        """
        Post-processes an ``XlsxExporter`` workbook in memory to apply journal
        header/panel/highlight fills, italic footnote styling, and OOXML
        ``<mergeCells>`` spans while preserving strict ECMA-376 element order.
        """
        ET.register_namespace("", _SPREADSHEET_NS)
        ns = f"{{{_SPREADSHEET_NS}}}"

        with open(xlsx_path, "rb") as fh:
            orig_bytes = fh.read()

        with zipfile.ZipFile(io.BytesIO(orig_bytes), "r") as zf_in:
            members = {name: zf_in.read(name) for name in zf_in.namelist()}

        # 1. Extend xl/styles.xml with publication table fonts, fills, borders, and cellXfs
        styles_root = ET.fromstring(members["xl/styles.xml"])
        fonts_el = styles_root.find(f"{ns}fonts")
        fills_el = styles_root.find(f"{ns}fills")
        borders_el = styles_root.find(f"{ns}borders")
        cell_xfs_el = styles_root.find(f"{ns}cellXfs")

        if fonts_el is not None and fills_el is not None and borders_el is not None and cell_xfs_el is not None:
            # Append Font 2 (bold white), Font 3 (bold navy #003366), Font 4 (italic slate #475569)
            f_white_idx = len(list(fonts_el))
            fonts_el.append(
                ET.fromstring(
                    f'<font xmlns="{_SPREADSHEET_NS}"><b/><sz val="11"/>'
                    f'<color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
                )
            )
            f_navy_idx = f_white_idx + 1
            fonts_el.append(
                ET.fromstring(
                    f'<font xmlns="{_SPREADSHEET_NS}"><b/><sz val="11"/>'
                    f'<color rgb="FF003366"/><name val="Calibri"/></font>'
                )
            )
            f_note_idx = f_white_idx + 2
            fonts_el.append(
                ET.fromstring(
                    f'<font xmlns="{_SPREADSHEET_NS}"><i/><sz val="9.5"/>'
                    f'<color rgb="FF475569"/><name val="Calibri"/></font>'
                )
            )
            fonts_el.set("count", str(len(list(fonts_el))))

            # Append Fill 3 (navy #003366), Fill 4 (panel #EDF2F7), Fill 5 (highlight #E8F5E9)
            fill_navy_idx = len(list(fills_el))
            for argb in ("FF003366", "FFEDF2F7", "FFE8F5E9"):
                fills_el.append(
                    ET.fromstring(
                        f'<fill xmlns="{_SPREADSHEET_NS}">'
                        f'<patternFill patternType="solid">'
                        f'<fgColor rgb="{argb}"/><bgColor indexed="64"/>'
                        f"</patternFill></fill>"
                    )
                )
            fill_panel_idx = fill_navy_idx + 1
            fill_hl_idx = fill_navy_idx + 2
            fills_el.set("count", str(len(list(fills_el))))

            # Append Border 2 (booktabs navy top+bottom)
            bdr_navy_idx = len(list(borders_el))
            borders_el.append(
                ET.fromstring(
                    f'<border xmlns="{_SPREADSHEET_NS}"><left/><right/>'
                    f'<top style="thin"><color rgb="FF003366"/></top>'
                    f'<bottom style="thin"><color rgb="FF003366"/></bottom>'
                    f"<diagonal/></border>"
                )
            )
            borders_el.set("count", str(len(list(borders_el))))

            # Append CellXfs
            base_xf_count = len(list(cell_xfs_el))
            xf_super = base_xf_count
            xf_header = base_xf_count + 1
            xf_panel = base_xf_count + 2
            xf_hl = base_xf_count + 3
            xf_hl_bold = base_xf_count + 4
            xf_note = base_xf_count + 5

            cell_xfs_el.append(
                ET.fromstring(
                    f'<xf xmlns="{_SPREADSHEET_NS}" numFmtId="0" fontId="{f_white_idx}" '
                    f'fillId="{fill_navy_idx}" borderId="{bdr_navy_idx}" xfId="0" '
                    f'applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
                    f'<alignment horizontal="center" vertical="center"/></xf>'
                )
            )
            cell_xfs_el.append(
                ET.fromstring(
                    f'<xf xmlns="{_SPREADSHEET_NS}" numFmtId="0" fontId="{f_white_idx}" '
                    f'fillId="{fill_navy_idx}" borderId="{bdr_navy_idx}" xfId="0" '
                    f'applyFont="1" applyFill="1" applyBorder="1"/>'
                )
            )
            cell_xfs_el.append(
                ET.fromstring(
                    f'<xf xmlns="{_SPREADSHEET_NS}" numFmtId="0" fontId="{f_navy_idx}" '
                    f'fillId="{fill_panel_idx}" borderId="{bdr_navy_idx}" xfId="0" '
                    f'applyFont="1" applyFill="1" applyBorder="1"/>'
                )
            )
            cell_xfs_el.append(
                ET.fromstring(
                    f'<xf xmlns="{_SPREADSHEET_NS}" numFmtId="0" fontId="0" '
                    f'fillId="{fill_hl_idx}" borderId="0" xfId="0" applyFill="1"/>'
                )
            )
            cell_xfs_el.append(
                ET.fromstring(
                    f'<xf xmlns="{_SPREADSHEET_NS}" numFmtId="0" fontId="1" '
                    f'fillId="{fill_hl_idx}" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
                )
            )
            cell_xfs_el.append(
                ET.fromstring(
                    f'<xf xmlns="{_SPREADSHEET_NS}" numFmtId="0" fontId="{f_note_idx}" '
                    f'fillId="0" borderId="0" xfId="0" applyFont="1"/>'
                )
            )
            cell_xfs_el.set("count", str(len(list(cell_xfs_el))))
            members["xl/styles.xml"] = (
                b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                + ET.tostring(styles_root, encoding="utf-8")
            )

            # 2. Apply style indices + <mergeCells> in xl/worksheets/sheet1.xml
            ws_root = ET.fromstring(members["xl/worksheets/sheet1.xml"])
            sheet_data = ws_root.find(f"{ns}sheetData")
            if sheet_data is not None:
                for row_el in sheet_data.findall(f"{ns}row"):
                    r_num = int(row_el.get("r", "0"))
                    row_style: Optional[int] = None
                    if super_header_excel_row is not None and r_num == super_header_excel_row:
                        row_style = xf_super
                    elif r_num == col_header_excel_row:
                        row_style = xf_header
                    elif r_num in panel_excel_rows:
                        row_style = xf_panel
                    elif r_num in highlight_excel_rows:
                        row_style = xf_hl
                    elif r_num in note_excel_rows:
                        row_style = xf_note

                    if row_style is None:
                        continue

                    existing_by_col: Dict[int, ET.Element] = {}
                    for c_el in list(row_el.findall(f"{ns}c")):
                        ref = c_el.get("r", "")
                        letters = "".join(ch for ch in ref if ch.isalpha())
                        c_idx = 0
                        for ch in letters.upper():
                            c_idx = c_idx * 26 + (ord(ch) - 64)
                        c_idx = max(0, c_idx - 1)
                        existing_by_col[c_idx] = c_el

                    # Ensure every column in styled/merged rows carries explicit style fill
                    for c_idx in range(num_cols):
                        c_el = existing_by_col.get(c_idx)
                        if c_el is None:
                            ref = f"{cls._col_idx_to_excel_letters(c_idx)}{r_num}"
                            c_el = ET.Element(f"{ns}c", {"r": ref})
                            existing_by_col[c_idx] = c_el
                        if r_num in highlight_excel_rows and (r_num, c_idx) in bold_excel_cells:
                            c_el.set("s", str(xf_hl_bold))
                        else:
                            c_el.set("s", str(row_style))

                    # Rebuild row children in ascending column order
                    for child in list(row_el):
                        row_el.remove(child)
                    for c_idx in sorted(existing_by_col.keys()):
                        row_el.append(existing_by_col[c_idx])

            if merge_ranges:
                old_mc = ws_root.find(f"{ns}mergeCells")
                if old_mc is not None:
                    ws_root.remove(old_mc)
                mc_el = ET.Element(f"{ns}mergeCells", {"count": str(len(merge_ranges))})
                for rng in merge_ranges:
                    ET.SubElement(mc_el, f"{ns}mergeCell", {"ref": rng})
                # Insert <mergeCells> immediately after <sheetData> per ECMA-376 XSD order
                children = list(ws_root)
                sd_pos = children.index(sheet_data) if sheet_data in children else len(children) - 1
                ws_root.insert(sd_pos + 1, mc_el)

            members["xl/worksheets/sheet1.xml"] = (
                b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                + ET.tostring(ws_root, encoding="utf-8")
            )

        out_buf = io.BytesIO()
        with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf_out:
            for name, payload in members.items():
                zf_out.writestr(name, payload)
        atomic_write_bytes(xlsx_path, out_buf.getvalue())

    @classmethod
    def to_xlsx_table(
        cls,
        dataset: TabularDataset,
        output_path: str,
        spec: Optional[TableFormatSpec] = None,
        *,
        sheet_name: Optional[str] = None,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
        freeze_header: bool = True,
    ) -> str:
        """
        Exports a ``TabularDataset`` to a native OOXML ``.xlsx`` workbook by
        delegating cleanly to ``XlsxExporter.export_sheets_to_xlsx`` and
        applying rich ``TableFormatSpec`` merges, panel banners, highlight row
        fills, bold winning cells, and italic table notes.
        """
        from .xlsx_export import XlsxExporter

        if not output_path:
            raise ValueError("output_path cannot be empty")
        target_cols, col_indices, rows = cls._extract_target_slice(dataset, max_rows, cols)
        if not target_cols:
            raise ValueError("Cannot export empty dataset with zero columns to XLSX.")

        num_cols = len(target_cols)
        valid_groups = cls._normalize_header_groups(spec.header_groups, num_cols) if spec else []
        panel_map = cls._normalize_panels(spec.panels, len(rows)) if spec else {}
        bold_coords = cls._resolve_bold_cells(rows, target_cols, col_indices, spec, panel_map)
        hl_rows = cls._normalize_highlight_rows(spec.highlight_rows, len(rows)) if spec else set()
        clean_notes = (
            [str(n).strip() for n in spec.table_notes if str(n).strip()]
            if spec and spec.table_notes
            else []
        )

        # Build sheet rows cleanly so XlsxExporter produces all sharedStrings, types, & widths
        sheet_rows: List[List[Any]] = []
        bold_sheet_cells: List[Tuple[int, int]] = []
        bold_excel_cells: Set[Tuple[int, int]] = set()
        panel_excel_rows: Set[int] = set()
        highlight_excel_rows: Set[int] = set()
        note_excel_rows: Set[int] = set()
        merge_ranges: List[str] = []

        last_col_letter = cls._col_idx_to_excel_letters(num_cols - 1)
        has_rich_layout = bool(valid_groups or panel_map or hl_rows or clean_notes)

        if not has_rich_layout:
            # Pure flat table -> direct XlsxExporter columns + rows + bold_cells
            for r_idx, r in enumerate(rows):
                sheet_rows.append([r[ds_idx] if ds_idx < len(r) else "" for ds_idx in col_indices])
            bold_sheet_cells = sorted(bold_coords)
            s_name = str(sheet_name or dataset.name or "Table")
            return XlsxExporter.export_sheets_to_xlsx(
                {
                    s_name: {
                        "columns": target_cols,
                        "rows": sheet_rows,
                        "bold_cells": bold_sheet_cells,
                        "freeze_row": 1 if freeze_header else 0,
                        "allow_inline_formulas": False,
                    }
                },
                output_path,
                freeze_header=freeze_header,
            )

        # Rich layout: assemble all rows explicitly (no implicit XlsxExporter header row 1)
        # so multi-tier super-header sits cleanly on Excel row 1 and column headers on row 2.
        super_header_excel_row: Optional[int] = None
        if valid_groups:
            super_header_excel_row = 1
            super_row: List[Any] = [""] * num_cols
            for lbl_txt, start_col, end_col in valid_groups:
                super_row[start_col - 1] = lbl_txt
                if end_col > start_col:
                    c1 = cls._col_idx_to_excel_letters(start_col - 1)
                    c2 = cls._col_idx_to_excel_letters(end_col - 1)
                    merge_ranges.append(f"{c1}1:{c2}1")
            sheet_rows.append(super_row)
            for c_i in range(num_cols):
                bold_sheet_cells.append((0, c_i))

        col_header_row_idx = len(sheet_rows)
        col_header_excel_row = col_header_row_idx + 1
        sheet_rows.append(list(target_cols))
        for c_i in range(num_cols):
            bold_sheet_cells.append((col_header_row_idx, c_i))

        for r_idx, r in enumerate(rows):
            for p_title in panel_map.get(r_idx, ()):
                p_row_idx = len(sheet_rows)
                p_excel_row = p_row_idx + 1
                panel_row: List[Any] = [""] * num_cols
                panel_row[0] = p_title
                sheet_rows.append(panel_row)
                panel_excel_rows.add(p_excel_row)
                bold_sheet_cells.append((p_row_idx, 0))
                if num_cols > 1:
                    merge_ranges.append(f"A{p_excel_row}:{last_col_letter}{p_excel_row}")

            d_row_idx = len(sheet_rows)
            d_excel_row = d_row_idx + 1
            sheet_rows.append([r[ds_idx] if ds_idx < len(r) else "" for ds_idx in col_indices])
            if r_idx in hl_rows:
                highlight_excel_rows.add(d_excel_row)
            for c_pos in range(num_cols):
                if (r_idx, c_pos) in bold_coords:
                    bold_sheet_cells.append((d_row_idx, c_pos))
                    bold_excel_cells.add((d_excel_row, c_pos))

        for p_title in panel_map.get(len(rows), ()):
            p_row_idx = len(sheet_rows)
            p_excel_row = p_row_idx + 1
            panel_row = [""] * num_cols
            panel_row[0] = p_title
            sheet_rows.append(panel_row)
            panel_excel_rows.add(p_excel_row)
            bold_sheet_cells.append((p_row_idx, 0))
            if num_cols > 1:
                merge_ranges.append(f"A{p_excel_row}:{last_col_letter}{p_excel_row}")

        for note in clean_notes:
            n_row_idx = len(sheet_rows)
            n_excel_row = n_row_idx + 1
            note_row: List[Any] = [""] * num_cols
            note_row[0] = note
            sheet_rows.append(note_row)
            note_excel_rows.add(n_excel_row)
            if num_cols > 1:
                merge_ranges.append(f"A{n_excel_row}:{last_col_letter}{n_excel_row}")

        s_name = str(sheet_name or dataset.name or "Table")
        written_path = XlsxExporter.export_sheets_to_xlsx(
            {
                s_name: {
                    "columns": [],
                    "rows": sheet_rows,
                    "bold_cells": bold_sheet_cells,
                    "freeze_row": col_header_excel_row if freeze_header else 0,
                    "allow_inline_formulas": False,
                }
            },
            output_path,
            freeze_header=freeze_header,
        )

        cls._apply_rich_xlsx_styling(
            written_path,
            num_cols=num_cols,
            super_header_excel_row=super_header_excel_row,
            col_header_excel_row=col_header_excel_row,
            panel_excel_rows=panel_excel_rows,
            highlight_excel_rows=highlight_excel_rows,
            bold_excel_cells=bold_excel_cells,
            note_excel_rows=note_excel_rows,
            merge_ranges=merge_ranges,
        )
        return written_path

    # ------------------------------------------------------------------
    # 6. Multi-Panel Table Composition & Unified Dispatcher
    # ------------------------------------------------------------------

    @classmethod
    def build_multi_panel_dataset(
        cls,
        panels: Sequence[Tuple[str, TabularDataset]],
        *,
        name: str = "Multi-Panel Table",
        cols: Optional[List[str]] = None,
    ) -> Tuple[TabularDataset, List[Dict[str, Any]]]:
        """
        Concatenates a sequence of ``(panel_title, TabularDataset)`` pairs into
        a single aligned ``TabularDataset`` plus its corresponding ``panels``
        metadata list ``[{"row_index": ..., "title": ...}, ...]``.
        """
        valid_panels = [(str(title), ds) for title, ds in (panels or ()) if ds is not None and ds.columns]
        if not valid_panels:
            return TabularDataset(name=name, columns=[], rows=[]), []

        if cols:
            unified_cols = list(cols)
        else:
            unified_cols = []
            seen: Set[str] = set()
            for _, ds in valid_panels:
                for c in ds.columns:
                    if c not in seen:
                        unified_cols.append(c)
                        seen.add(c)

        combined_rows: List[List[Any]] = []
        panel_entries: List[Dict[str, Any]] = []
        for title, ds in valid_panels:
            panel_entries.append({"row_index": len(combined_rows), "title": title})
            col_lookup = {c: i for i, c in enumerate(ds.columns)}
            for r in ds.rows:
                aligned_row = [
                    r[col_lookup[c]] if c in col_lookup and col_lookup[c] < len(r) else ""
                    for c in unified_cols
                ]
                combined_rows.append(aligned_row)

        combined_ds = TabularDataset(name=name, columns=unified_cols, rows=combined_rows)
        return combined_ds, panel_entries

    @classmethod
    def export_multi_panel_table(
        cls,
        panels: Sequence[Tuple[str, TabularDataset]],
        fmt: str = "latex",
        *,
        output_path: Optional[str] = None,
        spec: Optional[TableFormatSpec] = None,
        caption: str = "Multi-Panel Summary",
        label: str = "tab:multipanel",
        cols: Optional[List[str]] = None,
        max_rows: Optional[int] = None,
        use_booktabs: bool = True,
        center: bool = True,
        standalone: bool = False,
        sheet_name: Optional[str] = None,
    ) -> Union[str, bytes]:
        """
        Composes a sequence of ``(panel_title, TabularDataset)`` panels and
        exports them in one call to ``"latex"``, ``"html"``, ``"markdown"``,
        ``"docx"``, ``"xlsx"``, ``"csv"``, or ``"tsv"``.
        """
        fmt_norm = str(fmt or "latex").strip().lower()
        combined_ds, panel_entries = cls.build_multi_panel_dataset(panels, cols=cols)
        if not combined_ds.columns:
            return "" if fmt_norm not in ("docx", "xlsx") else b""

        base_spec = spec or TableFormatSpec()
        merged_spec = TableFormatSpec(
            header_groups=list(base_spec.header_groups),
            panels=panel_entries,
            bold_best_cols=dict(base_spec.bold_best_cols),
            bold_cells=set(base_spec.bold_cells),
            highlight_rows=list(base_spec.highlight_rows),
            table_notes=list(base_spec.table_notes),
            short_caption=base_spec.short_caption,
            caption=base_spec.caption or caption,
            label=base_spec.label or label,
            landscape=base_spec.landscape,
            panel_scope_bold_best=base_spec.panel_scope_bold_best,
            table_env=base_spec.table_env,
            use_tabularx=base_spec.use_tabularx,
            use_longtable=base_spec.use_longtable,
            col_spec=base_spec.col_spec,
            table_width=base_spec.table_width,
            row_spans=list(base_spec.row_spans),
            multirow_headers=base_spec.multirow_headers,
            preserve_latex_refs=base_spec.preserve_latex_refs,
            font_size=base_spec.font_size,
            tabcolsep_pt=base_spec.tabcolsep_pt,
            arraystretch=base_spec.arraystretch,
            use_threeparttable=base_spec.use_threeparttable,
            fit_to_width=base_spec.fit_to_width,
        )

        if fmt_norm in ("latex", "tex", "booktabs"):
            out = cls.to_latex(
                combined_ds,
                max_rows=max_rows,
                cols=cols,
                caption=caption,
                label=label,
                use_booktabs=use_booktabs,
                center=center,
                spec=merged_spec,
            )
            if output_path:
                atomic_write(output_path, out)
            return out

        if fmt_norm in ("html", "htm"):
            out = cls.to_html(
                combined_ds,
                max_rows=max_rows,
                cols=cols,
                caption=caption,
                spec=merged_spec,
                standalone=standalone,
            )
            if output_path:
                atomic_write(output_path, out)
            return out

        if fmt_norm in ("markdown", "md"):
            out = cls.to_markdown(
                combined_ds,
                max_rows=max_rows,
                cols=cols,
                spec=merged_spec,
            )
            if output_path:
                atomic_write(output_path, out)
            return out

        if fmt_norm == "docx":
            return cls.to_docx_table(
                combined_ds,
                output_path=output_path,
                spec=merged_spec,
                caption=caption,
                max_rows=max_rows,
                cols=cols,
            )

        if fmt_norm == "xlsx":
            if not output_path:
                raise ValueError("output_path is required when exporting multi-panel tables to 'xlsx'.")
            return cls.to_xlsx_table(
                combined_ds,
                output_path=output_path,
                spec=merged_spec,
                sheet_name=sheet_name or caption[:31] or "MultiPanel",
                max_rows=max_rows,
                cols=cols,
            )

        if fmt_norm == "csv":
            out = cls.to_csv(combined_ds, cols=cols)
            if output_path:
                atomic_write(output_path, out)
            return out

        if fmt_norm == "tsv":
            out = cls.to_tsv(combined_ds, cols=cols)
            if output_path:
                atomic_write(output_path, out)
            return out

        raise ValueError(f"Unsupported multi-panel export format: {fmt!r}")

    @classmethod
    def export_latex(
        cls,
        dataset: TabularDataset,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
        caption: str = "Dataset Summary",
        label: str = "tab:dataset",
        use_booktabs: bool = True,
        center: bool = True,
        spec: Optional[TableFormatSpec] = None,
        short_caption: Optional[str] = None,
    ) -> str:
        """Export publication LaTeX table (supports ``\\caption[Short Heading]{Full Detailed Caption}``)."""
        return cls.to_latex(
            dataset,
            max_rows=max_rows,
            cols=cols,
            caption=caption,
            label=label,
            use_booktabs=use_booktabs,
            center=center,
            spec=spec,
            short_caption=short_caption,
        )

    @classmethod
    def export_markdown(
        cls,
        dataset: TabularDataset,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
        spec: Optional[TableFormatSpec] = None,
        caption: Optional[str] = None,
        short_caption: Optional[str] = None,
    ) -> str:
        """Export GitHub-Flavored Markdown table (supports ``<!-- lot: Short Heading -->`` + full caption)."""
        return cls.to_markdown(
            dataset,
            max_rows=max_rows,
            cols=cols,
            spec=spec,
            caption=caption,
            short_caption=short_caption,
        )

    @classmethod
    def export_docx(
        cls,
        dataset: TabularDataset,
        output_path: Optional[str] = None,
        spec: Optional[TableFormatSpec] = None,
        *,
        doc: Optional[Any] = None,
        caption: Optional[str] = None,
        short_caption: Optional[str] = None,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
    ) -> Union[str, bytes]:
        """Export native Word ``.docx`` booktabs table with hidden ``TC`` LOT short heading + visible full caption."""
        return cls.to_docx_table(
            dataset,
            output_path=output_path,
            spec=spec,
            doc=doc,
            caption=caption,
            short_caption=short_caption,
            max_rows=max_rows,
            cols=cols,
        )

    # ------------------------------------------------------------------
    # 7. RFC-Compliant CSV & TSV Export
    # ------------------------------------------------------------------

    _SAFE_SIGNED_NUMBER_RE = re.compile(
        r"^[+-](?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z"
    )
    _CSV_LEADING_WS_CTRL_RE = re.compile(
        r"^[\s\x00-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]+"
    )

    _CSV_FORMULA_TRIGGERS = (
        "=", "+", "-", "@",
        "\uff1d", "\uff0b", "\uff0d", "\uff20",
        "\ufe66", "\ufe62", "\ufe63", "\ufe6b", "\u2212",
    )

    @classmethod
    def _neutralize_csv_cell(cls, val: Any) -> Any:
        if not isinstance(val, str) or not val:
            return val
        if cls._SAFE_SIGNED_NUMBER_RE.match(val):
            try:
                if math.isfinite(float(val)):
                    return val
            except (ValueError, OverflowError) as exc:
                log_suppressed(_logger, f"Signed numeric CSV probe fell back to neutralization for {val!r}", exc)
        stripped = cls._CSV_LEADING_WS_CTRL_RE.sub("", val)
        if (
            val[0] in cls._CSV_FORMULA_TRIGGERS
            or val[0] in ("\t", "\r", "\n")
            or stripped.startswith(cls._CSV_FORMULA_TRIGGERS)
        ):
            return "'" + val
        return val

    @classmethod
    def to_csv(
        cls,
        dataset: TabularDataset,
        cols: Optional[List[str]] = None,
        *,
        sanitize_formulas: bool = True,
    ) -> str:
        out = io.StringIO()
        target_cols = [c for c in (cols or dataset.columns) if c in dataset.columns]
        writer = csv.writer(out)
        writer.writerow([cls._neutralize_csv_cell(c) if sanitize_formulas else c for c in target_cols])
        indices = [dataset.columns.index(c) for c in target_cols]
        for r in dataset.rows:
            row_out = [r[i] if i < len(r) else "" for i in indices]
            if sanitize_formulas:
                row_out = [cls._neutralize_csv_cell(v) for v in row_out]
            writer.writerow(row_out)
        return out.getvalue()

    @classmethod
    def to_tsv(
        cls,
        dataset: TabularDataset,
        cols: Optional[List[str]] = None,
        *,
        sanitize_formulas: bool = True,
    ) -> str:
        out = io.StringIO()
        target_cols = [c for c in (cols or dataset.columns) if c in dataset.columns]
        writer = csv.writer(out, delimiter="\t")
        writer.writerow([cls._neutralize_csv_cell(c) if sanitize_formulas else c for c in target_cols])
        indices = [dataset.columns.index(c) for c in target_cols]
        for r in dataset.rows:
            row_out = [r[i] if i < len(r) else "" for i in indices]
            if sanitize_formulas:
                row_out = [cls._neutralize_csv_cell(v) for v in row_out]
            writer.writerow(row_out)
        return out.getvalue()
