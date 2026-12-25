"""
Multi-Writer — CellMatrix: Pure-Python MIT Native `.xlsx` Exporter & Importer
==============================================================================
Module:       multi_writer.data_studio.xlsx_export
Layer:        Data Studio — CellMatrix (ECMA-376 `.xlsx` Compatibility)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`zipfile`, `xml.etree.ElementTree`, `io`,
              `re`, `math`)

Purpose:
    Writes and reads ECMA-376 OOXML SpreadsheetML (`.xlsx`) multi-sheet
    workbooks without third-party spreadsheet dependencies, preserving live
    `<f>` formulas alongside cached `<v>` values, styled bold headers,
    auto-sized widths, freeze panes, and `<conditionalFormatting>` rules.

Security & Rootless Invariants:
    - Zero external dependencies and zero dynamic code evaluation; commits
      `.xlsx` files atomically via `atomic_write_bytes`.
    - Enforces Zip-Slip traversal and Zip-Bomb size/ratio guards on `.xlsx`
      imports and strips illegal XML 1.0 control bytes cleanly.

Key Exports:
    - `XlsxExporter`
"""

from __future__ import annotations

import html
import io
import math
import os
import posixpath
import re
import zipfile
import zlib
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write_bytes

if TYPE_CHECKING:
    from .dataset import TabularDataset

_logger = get_logger("data_studio.xlsx_export")

_SPREADSHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_DOC_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_PKG_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CONTENT_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

_INVALID_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_INVALID_SHEET_NAME_RE = re.compile(r"[:\\/?*\[\]]")
_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
_HEX_COLOR_RE = re.compile(r"^#?([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")
_STRICT_NUMBER_RE = re.compile(
    r"^[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$"
)
_SAFE_SQREF_RE = re.compile(r"^[A-Za-z]{1,3}\d+(?::[A-Za-z]{1,3}\d+)?(?:\s+[A-Za-z]{1,3}\d+(?::[A-Za-z]{1,3}\d+)?)*$")

_MAX_ZIP_FILES = 4_000
_MAX_ZIP_MEMBER_BYTES = 50 * 1024 * 1024  # 50 MiB
_MAX_TOTAL_UNCOMPRESSED_BYTES = 150 * 1024 * 1024  # 150 MiB cumulative across all archive members
_MAX_ZIP_RATIO = 200.0
_XML_XXE_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_XXE_TEXT_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _assert_no_xml_xxe(xml_bytes: bytes, member_name: str = "XML") -> None:
    """Reject XML <!DOCTYPE / <!ENTITY (XXE & Billion-Laughs) declarations across UTF-8/16/32 + NUL-stripped bytes."""
    if not xml_bytes:
        return
    if _XML_XXE_RE.search(xml_bytes):
        raise ValueError(
            f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in XLSX member {member_name!r}."
        )
    if b"\x00" in xml_bytes and _XML_XXE_RE.search(xml_bytes.replace(b"\x00", b"")):
        raise ValueError(
            f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in XLSX member {member_name!r}."
        )
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        if _XML_XXE_TEXT_RE.search(xml_bytes.decode(enc, errors="replace")):
            raise ValueError(
                f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in XLSX member {member_name!r}."
            )
        if enc.startswith("utf-16") and len(xml_bytes) > 1:
            if _XML_XXE_TEXT_RE.search(xml_bytes[1:].decode(enc, errors="replace")):
                raise ValueError(
                    f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in XLSX member {member_name!r}."
                )
_MAX_EXCEL_ROWS = 1_048_576
_MAX_EXCEL_COLS = 16_384
_MAX_IMPORT_DENSE_CELLS = 1_000_000  # Prevents 1-cell ZZ5000 (3.51M) / XFD1048576 OOM amplification

_CF_OPERATOR_MAP: Dict[str, str] = {
    "gt": "greaterThan",
    ">": "greaterThan",
    "greaterthan": "greaterThan",
    "lt": "lessThan",
    "<": "lessThan",
    "lessthan": "lessThan",
    "gte": "greaterThanOrEqual",
    ">=": "greaterThanOrEqual",
    "greaterthanorequal": "greaterThanOrEqual",
    "lte": "lessThanOrEqual",
    "<=": "lessThanOrEqual",
    "lessthanorequal": "lessThanOrEqual",
    "eq": "equal",
    "=": "equal",
    "==": "equal",
    "equal": "equal",
    "neq": "notEqual",
    "!=": "notEqual",
    "<>": "notEqual",
    "notequal": "notEqual",
}

_EXCEL_ERRORS = frozenset({
    "#CYCLE!", "#ERROR!", "#DIV/0!", "#NUM!", "#VALUE!", "#REF!", "#NAME?", "#N/A",
    "#SPILL!", "#CALC!", "#RANGE!",
})

_DANGEROUS_FORMULA_FUNC_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?:[A-Za-z0-9_]+\.)*"
    r"(?:WEBSERVICE|HYPERLINK|IMPORTXML|IMPORTDATA|IMPORTHTML|IMPORTFEED|"
    r"IMPORTRANGE|FILTERXML|EUROCONVERT|RTD|CALL|REGISTER\.ID|REGISTER|EXEC|DDE|"
    r"SQL\.REQUEST|INFO|CELL|CUBEVALUE|CUBEMEMBER|CUBESET|CUBESETCOUNT|CUBEKPIMEMBER|"
    r"CUBERANKEDMEMBER|CUBEMEMBERPROPERTY|FIELDVALUE|ENCODEURL|TRANSLATE|DETECTLANGUAGE|COPILOT|"
    r"EVALUATE|FILE\.DELETE|SEND\.MAIL|FOPEN|FCLOSE|FREADLN|FREAD|FWRITE|FWRITELN|FPOS|FSIZE|"
    r"GET\.WORKSPACE|GET\.WORKBOOK|GET\.CELL|GET\.DOCUMENT|GET\.WINDOW|"
    r"GET\.NAME|GET\.FORMULA|SET\.NAME|DEFINE\.NAME|DELETE\.NAME|DIRECTORY|"
    r"FORMULA\.ARRAY|FORMULA\.REPLACE|FORMULA\.FILL|FORMULA|OPEN|SAVE\.AS|SAVE\.COPY\.AS|SAVE\.WORKSPACE|"
    r"UPDATE\.LINK|CHANGE\.LINK|VBA\.INSERT\.FILE|INSERT\.OBJECT|CREATE\.OBJECT|"
    r"SEND\.KEYS|ON\.TIME|ON\.KEY|ON\.DATA|ON\.ENTRY|ON\.SHEET|ON\.WINDOW|"
    r"ON\.DOUBLECLICK|ON\.RECALC|GOTO|APP\.ACTIVATE|ACTIVATE|CALLER|"
    r"WORKBOOK\.SELECT|WORKBOOK\.INSERT|WORKBOOK\.ACTIVATE|WORKBOOK\.ADD|WORKBOOK\.MOVE|WORKBOOK\.COPY|"
    r"UNREGISTER|DIALOG\.BOX|NEW|CLOSE|"
    r"FILES|LINKS|NAMES|DOCUMENTS|WINDOWS|STEP|RESUME|RETURN|"
    r"REQUEST|ALERT|RUN|HALT|INITIATE|EXECUTE|POKE|TERMINATE|SET\.VALUE|"
    r"PY|IMAGE|STOCKHISTORY|SHELL|SYSTEM|CMD|POWERSHELL|MSHTA|WSCRIPT|"
    r"CSCRIPT|REGSVR32|CERTUTIL|RUNDLL32)\s*\(",
    re.IGNORECASE,
)
_DANGEROUS_FORMULA_CMD_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?:[A-Za-z0-9_]+\.)*(?:CMD|COMMAND|POWERSHELL|PWSH|MSEXCEL|WINWORD|"
    r"SOFFICE|MSHTA|WSCRIPT|CSCRIPT|RUNDLL32|REGSVR32)(?:\.exe)?\b\s*(?:\||!|'|\"|/c|-c)",
    re.IGNORECASE,
)
_DANGEROUS_SHEET_REF_NAMES = frozenset({
    "cmd", "command", "powershell", "pwsh", "msexcel", "winword",
    "soffice", "mshta", "wscript", "cscript", "rundll32", "regsvr32",
    "shell", "system",
})
_DOUBLE_QUOTED_STR_RE = re.compile(r'"(?:""|[^"])*"')
_INTERNAL_SHEET_REF_RE = re.compile(
    r"(?P<sheet>[A-Za-z_][A-Za-z0-9_.]{0,30}|'[^'\[\]\\/:?*|\x00-\x1f]{1,31}')!"
    r"\$?[A-Za-z]{1,3}\$?[1-9]\d*(?::\$?[A-Za-z]{1,3}\$?[1-9]\d*)?"
)
_EXTERNAL_REF_MARKER_RE = re.compile(r"\[|\]|\\\\|://|#\$", re.IGNORECASE)
_EXTERNAL_URI_RE = re.compile(r"(?:://|#\$)", re.IGNORECASE)


def _is_dangerous_formula(
    formula: str,
    allowed_sheet_names: Optional[set] = None,
) -> bool:
    """
    Returns True if ``formula`` contains DDE, external-link, or exfiltration constructs
    (``|``, external ``://`` / ``#$`` URIs, untrusted ``!``, ``CMD``, ``WEBSERVICE``,
    ``HYPERLINK``, ``IMPORTXML``, ``EUROCONVERT``, ``RTD``, ``CALL``, ``REGISTER.ID``, etc.).
    Legitimate internal cross-sheet cell references (e.g. ``Sheet1!B5*2``) targeting sheets
    present in the workbook are allowed.
    """
    raw = _normalize_formula_text(formula)
    if not raw:
        return False
    # Pipe '|' is DDE syntax (e.g. CMD|'/C calc'!A0) and never needed in standard formulas.
    if "|" in raw:
        return True
    # Block external URI schemes (file://, http://, https://, ftp://) and ODF external sheet refs (#$)
    if _EXTERNAL_URI_RE.search(raw):
        return True
    if _DANGEROUS_FORMULA_FUNC_RE.search(raw) or _DANGEROUS_FORMULA_CMD_RE.search(raw):
        return True
    # Strip double-quoted string literals before inspecting '!' references (Excel quotes sheet names with single quotes).
    unquoted = _DOUBLE_QUOTED_STR_RE.sub('""', raw)
    if "!" in unquoted:
        if _EXTERNAL_REF_MARKER_RE.search(unquoted):
            return True

        def _validate_sheet_ref(match: re.Match) -> str:
            sname = match.group("sheet")
            if sname.startswith("'") and sname.endswith("'"):
                sname = sname[1:-1]
            low = sname.strip().lower()
            if not low or low in _DANGEROUS_SHEET_REF_NAMES:
                return match.group(0)
            if allowed_sheet_names is not None and low not in allowed_sheet_names:
                return match.group(0)
            return "__SAFE_REF__"

        cleaned = _INTERNAL_SHEET_REF_RE.sub(_validate_sheet_ref, unquoted)
        if "!" in cleaned:
            return True
    return False


_FORMULA_LEADING_INVIS_RE = re.compile(
    r"^[\s\x00-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]+"
)


_FORMULA_TRIGGER_CHARS = (
    "=", "+", "-", "@",
    "\uff1d", "\uff0b", "\uff0d", "\uff20",
    "\ufe66", "\ufe62", "\ufe63", "\ufe6b", "\u2212",
)


def _neutralize_formula_literal(text: str) -> str:
    """Neutralizes a blocked formula string into a safe plain-text literal."""
    cleaned = _INVALID_XML_CHARS_RE.sub("", str(text or ""))
    if not cleaned:
        return cleaned
    stripped = _FORMULA_LEADING_INVIS_RE.sub("", cleaned)
    if (
        cleaned[0] in _FORMULA_TRIGGER_CHARS
        or cleaned[0] in ("\t", "\r", "\n")
        or stripped.startswith(_FORMULA_TRIGGER_CHARS)
    ):
        return "'" + cleaned
    return cleaned


def _xml_clean(text: Any) -> str:
    """Strips illegal XML 1.0 control chars and escapes XML entities."""
    raw = "" if text is None else str(text)
    cleaned = _INVALID_XML_CHARS_RE.sub("", raw)
    return html.escape(cleaned, quote=True)


def _col_index_to_letters(idx: int) -> str:
    """Converts 0-based column index to Excel column letters (0 -> 'A', 26 -> 'AA')."""
    chars: List[str] = []
    n = int(idx) + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def _col_letters_to_index(letters: str) -> int:
    """Converts Excel column letters ('A', 'AA') to 0-based column index."""
    idx = 0
    for ch in letters.upper():
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - 64)
    return max(0, idx - 1)


def _sanitize_sheet_name(name: str, used: set, fallback_index: int) -> str:
    r"""Sanitizes and deduplicates an Excel worksheet name (<= 31 chars, no []:*?/\, no XML ctrl chars)."""
    # Strip illegal XML 1.0 control chars BEFORE dedup so "A" and "A\x00" never collide post-clean.
    cleaned = _INVALID_XML_CHARS_RE.sub("", str(name or ""))
    base = _INVALID_SHEET_NAME_RE.sub("_", cleaned.strip()).strip().strip("'")
    if not base:
        base = f"Sheet{fallback_index}"
    if base.lower() == "history":
        base = "History_1"
    candidate = base[:31].strip("'")
    if not candidate:
        candidate = f"Sheet{fallback_index}"
    suffix_num = 2
    while candidate.lower() in used or candidate.lower() == "history":
        suffix = f"_{suffix_num}"
        head = base[: max(1, 31 - len(suffix))].strip("'")
        if not head:
            head = f"Sheet{fallback_index}"[: max(1, 31 - len(suffix))]
        candidate = f"{head}{suffix}"[:31].strip("'")
        suffix_num += 1
    used.add(candidate.lower())
    return candidate


def _normalize_argb(color: Optional[str], default: str = "FFDCFCE7") -> str:
    """Converts '#RRGGBB' or 'AARRGGBB' into 8-hex OOXML ARGB uppercase string."""
    if not color:
        return default
    m = _HEX_COLOR_RE.match(str(color).strip())
    if not m:
        return default
    hex_part = m.group(1).upper()
    return hex_part if len(hex_part) == 8 else f"FF{hex_part}"


def _normalize_formula_text(formula: str) -> str:
    """Strips leading '=' for OOXML <f> tags while preserving clean formula text."""
    s = str(formula or "").strip()
    if s.startswith("="):
        s = s[1:].strip()
    return _INVALID_XML_CHARS_RE.sub("", s)


def _validate_zip_member_path(member: str, required_prefix: Optional[str] = None) -> str:
    """Guards against Zip Slip path traversal when opening untrusted .xlsx files."""
    if not member or "\x00" in member or "\\" in member:
        raise ValueError(f"Unsafe zip member path: {member!r}")
    if ".." in member.split("/"):
        raise ValueError(f"Path traversal detected in zip member: {member!r}")
    norm = posixpath.normpath(member.lstrip("/"))
    if norm.startswith("..") or norm.startswith("/") or ".." in norm.split("/"):
        raise ValueError(f"Normalized zip path escapes archive root: {member!r}")
    if required_prefix and not norm.startswith(required_prefix):
        raise ValueError(f"Zip member {norm!r} outside expected prefix {required_prefix!r}")
    return norm


def _safe_read_zip_member(
    zf: zipfile.ZipFile,
    member: str,
    max_bytes: int = _MAX_ZIP_MEMBER_BYTES,
    budget: Optional[List[int]] = None,
    *,
    force_xxe_check: bool = False,
) -> bytes:
    """Reads an OOXML ZIP member with streaming size, cumulative budget, compression-ratio, and XXE checks."""
    norm = _validate_zip_member_path(member)
    try:
        info = zf.getinfo(member)
    except KeyError:
        info = zf.getinfo(norm)
    if info.file_size > max_bytes:
        raise ValueError(f"Zip member {norm!r} exceeds size limit ({info.file_size} > {max_bytes})")
    if info.compress_size > 0 and info.file_size > 256 * 1024:
        if (info.file_size / float(info.compress_size)) > _MAX_ZIP_RATIO:
            raise ValueError(f"Zip Bomb detected in member {norm!r}")
    chunks: List[bytes] = []
    read_total = 0
    try:
        with zf.open(info, "r") as stream:
            while True:
                buf = stream.read(65536)
                if not buf:
                    break
                read_total += len(buf)
                if read_total > max_bytes:
                    raise ValueError(f"Zip member {norm!r} expanded beyond {max_bytes} bytes")
                if budget is not None:
                    budget[0] += len(buf)
                    if budget[0] > _MAX_TOTAL_UNCOMPRESSED_BYTES:
                        raise ValueError(
                            f"Archive cumulative decompressed size exceeds limit ({_MAX_TOTAL_UNCOMPRESSED_BYTES} bytes)"
                        )
                if read_total > 256 * 1024 and info.compress_size > 0:
                    if (read_total / float(info.compress_size)) > _MAX_ZIP_RATIO:
                        raise ValueError(f"Zip Bomb detected during streaming read of member {norm!r}")
                chunks.append(buf)
    except UnicodeDecodeError as exc:
        raise ValueError(f"Corrupt or unreadable XLSX archive member {norm!r}: {exc}") from exc
    except ValueError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError) as exc:
        raise ValueError(f"Corrupt or unreadable XLSX archive member {norm!r}: {exc}") from exc
    data = b"".join(chunks)
    if force_xxe_check or norm.lower().endswith((".xml", ".rels")):
        _assert_no_xml_xxe(data, norm)
    return data


def _try_parse_number(val: Any) -> Optional[Any]:
    """Parses strict numeric values cleanly while rejecting bools, non-finite floats, and '1,2,3' lists."""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return val if math.isfinite(val) else None
    if isinstance(val, str):
        s = val.strip()
        if not s or not _STRICT_NUMBER_RE.match(s):
            return None
        clean = s.replace(",", "") if "," in s else s
        try:
            fv = float(clean)
            if not math.isfinite(fv):
                return None
            if "." not in clean and "e" not in clean.lower():
                return int(clean)
            return fv
        except ValueError:
            return None
    return None


class _SharedStringsBuilder:
    """Deduplicating OOXML sharedStrings table builder."""

    def __init__(self) -> None:
        self._strings: List[str] = []
        self._index: Dict[str, int] = {}

    def add(self, text: str) -> int:
        cleaned = _INVALID_XML_CHARS_RE.sub("", str(text))
        idx = self._index.get(cleaned)
        if idx is None:
            idx = len(self._strings)
            self._index[cleaned] = idx
            self._strings.append(cleaned)
        return idx

    def to_xml(self) -> str:
        nodes = []
        for s in self._strings:
            esc = html.escape(s, quote=False)
            needs_preserve = (
                s != s.strip()
                or "\n" in s
                or "\r" in s
                or "\t" in s
                or "  " in s
            )
            preserve = ' xml:space="preserve"' if needs_preserve else ""
            nodes.append(f"<si><t{preserve}>{esc}</t></si>")
        count = len(self._strings)
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<sst xmlns="{_SPREADSHEET_NS}" count="{count}" uniqueCount="{count}">'
            f'{"".join(nodes)}'
            "</sst>"
        )


class XlsxExporter:
    """
    Pure-Python MIT OOXML SpreadsheetML (.xlsx) multi-sheet exporter and importer.
    Zero external dependencies; supports live <f> formulas + cached <v> values,
    bold headers, auto-sized columns, freeze panes, and conditional formatting.
    """

    @staticmethod
    def _build_styles_xml(dxf_colors: List[str]) -> str:
        dxf_nodes = "".join(
            "<dxf><fill><patternFill patternType=\"solid\">"
            f'<bgColor rgb="{argb}"/>'
            "</patternFill></fill></dxf>"
            for argb in dxf_colors
        )
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<styleSheet xmlns="{_SPREADSHEET_NS}">\n'
            '  <fonts count="2">\n'
            '    <font><sz val="11"/><name val="Calibri"/></font>\n'
            '    <font><b/><sz val="11"/><color rgb="FF0F172A"/><name val="Calibri"/></font>\n'
            '  </fonts>\n'
            '  <fills count="3">\n'
            '    <fill><patternFill patternType="none"/></fill>\n'
            '    <fill><patternFill patternType="gray125"/></fill>\n'
            '    <fill><patternFill patternType="solid"><fgColor rgb="FFE2E8F0"/><bgColor indexed="64"/></patternFill></fill>\n'
            '  </fills>\n'
            '  <borders count="2">\n'
            '    <border><left/><right/><top/><bottom/><diagonal/></border>\n'
            '    <border><left/><right/><top/><bottom style="thin"><color rgb="FF94A3B8"/></bottom><diagonal/></border>\n'
            '  </borders>\n'
            '  <cellStyleXfs count="1">\n'
            '    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>\n'
            '  </cellStyleXfs>\n'
            '  <cellXfs count="3">\n'
            '    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>\n'
            '    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>\n'
            '    <xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>\n'
            '  </cellXfs>\n'
            '  <cellStyles count="1">\n'
            '    <cellStyle name="Normal" xfId="0" builtinId="0"/>\n'
            '  </cellStyles>\n'
            f'  <dxfs count="{len(dxf_colors)}">{dxf_nodes}</dxfs>\n'
            "</styleSheet>"
        )

    @staticmethod
    def _encode_cell_xml(
        ref: str,
        value: Any,
        *,
        formula: Optional[str],
        style_idx: int,
        shared_strings: _SharedStringsBuilder,
        force_string: bool = False,
        allow_dangerous_formulas: bool = False,
        allowed_sheet_names: Optional[set] = None,
    ) -> str:
        s_attr = f' s="{style_idx}"' if style_idx else ""

        if formula:
            if not allow_dangerous_formulas and _is_dangerous_formula(
                formula, allowed_sheet_names=allowed_sheet_names
            ):
                _logger.warning(
                    "Blocked dangerous DDE/exfiltration formula in cell %s; downgraded to safe literal string",
                    ref,
                )
                safe_literal = _neutralize_formula_literal(formula)
                sid = shared_strings.add(safe_literal)
                return f'<c r="{ref}"{s_attr} t="s"><v>{sid}</v></c>'
            f_clean = _normalize_formula_text(formula)
            f_xml = f"<f>{html.escape(f_clean, quote=False)}</f>"
            if value is None:
                return f'<c r="{ref}"{s_attr}>{f_xml}</c>'
            if isinstance(value, bool):
                return f'<c r="{ref}"{s_attr} t="b">{f_xml}<v>{1 if value else 0}</v></c>'
            if isinstance(value, float) and not math.isfinite(value):
                return f'<c r="{ref}"{s_attr} t="e">{f_xml}<v>#NUM!</v></c>'
            if isinstance(value, (int, float)) and math.isfinite(float(value)):
                return f'<c r="{ref}"{s_attr}>{f_xml}<v>{value}</v></c>'
            if isinstance(value, str) and value in _EXCEL_ERRORS:
                return f'<c r="{ref}"{s_attr} t="e">{f_xml}<v>{_xml_clean(value)}</v></c>'
            num_val = _try_parse_number(value)
            if num_val is not None:
                return f'<c r="{ref}"{s_attr}>{f_xml}<v>{num_val}</v></c>'
            return f'<c r="{ref}"{s_attr} t="str">{f_xml}<v>{_xml_clean(value)}</v></c>'

        if value is None or value == "":
            if style_idx:
                return f'<c r="{ref}"{s_attr}/>'
            return ""

        if isinstance(value, float) and not math.isfinite(value):
            return f'<c r="{ref}"{s_attr} t="e"><v>#NUM!</v></c>'

        if isinstance(value, str) and value in _EXCEL_ERRORS:
            return f'<c r="{ref}"{s_attr} t="e"><v>{_xml_clean(value)}</v></c>'

        if force_string:
            sid = shared_strings.add(str(value))
            return f'<c r="{ref}"{s_attr} t="s"><v>{sid}</v></c>'

        if isinstance(value, bool):
            return f'<c r="{ref}"{s_attr} t="b"><v>{1 if value else 0}</v></c>'

        num_val = _try_parse_number(value)
        if num_val is not None:
            return f'<c r="{ref}"{s_attr}><v>{num_val}</v></c>'

        sid = shared_strings.add(str(value))
        return f'<c r="{ref}"{s_attr} t="s"><v>{sid}</v></c>'

    @staticmethod
    def _extract_sheet_rules(
        sheet_name: str,
        sheet_spec: Dict[str, Any],
        conditional_rules: Optional[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        rules: List[Dict[str, Any]] = []
        inline = sheet_spec.get("conditional_rules")
        if isinstance(inline, list):
            rules.extend(r for r in inline if isinstance(r, dict))
        if isinstance(conditional_rules, dict):
            sheet_rules = conditional_rules.get(sheet_name)
            if isinstance(sheet_rules, list):
                rules.extend(r for r in sheet_rules if isinstance(r, dict))
            elif isinstance(sheet_rules, dict):
                rules.append(sheet_rules)
            # Also support a single flat rule dict passed directly for all sheets
            if any(k in conditional_rules for k in ("type", "operator", "threshold", "formula")):
                rules.append(conditional_rules)
        elif isinstance(conditional_rules, list):
            rules.extend(r for r in conditional_rules if isinstance(r, dict))
        return rules

    @staticmethod
    def _build_worksheet_xml(
        sheet_name: str,
        sheet_spec: Dict[str, Any],
        *,
        tab_selected: bool,
        freeze_header: bool,
        shared_strings: _SharedStringsBuilder,
        rules: List[Dict[str, Any]],
        dxf_colors: List[str],
        allow_dangerous_formulas: bool = False,
        allowed_sheet_names: Optional[set] = None,
    ) -> str:
        columns = list(sheet_spec.get("columns") or [])
        rows = list(sheet_spec.get("rows") or [])
        allow_inline_formulas = bool(sheet_spec.get("allow_inline_formulas", False))
        raw_formulas = sheet_spec.get("formulas") or {}
        formulas: Dict[Tuple[int, int], str] = {}
        if isinstance(raw_formulas, dict):
            for k, v in raw_formulas.items():
                if isinstance(k, (tuple, list)) and len(k) == 2 and v:
                    r_k, c_k = int(k[0]), int(k[1])
                    if r_k < 0 or c_k < 0 or r_k >= _MAX_EXCEL_ROWS or c_k >= _MAX_EXCEL_COLS:
                        raise ValueError(
                            f"Formula coordinate ({r_k}, {c_k}) exceeds Excel OOXML limits "
                            f"({_MAX_EXCEL_ROWS} rows x {_MAX_EXCEL_COLS} cols)"
                        )
                    formulas[(r_k, c_k)] = str(v)

        bold_cells = set()
        for coord in sheet_spec.get("bold_cells") or ():
            if isinstance(coord, (tuple, list)) and len(coord) == 2:
                r_b, c_b = int(coord[0]), int(coord[1])
                if 0 <= r_b < _MAX_EXCEL_ROWS and 0 <= c_b < _MAX_EXCEL_COLS:
                    bold_cells.add((r_b, c_b))

        explicit_widths = list(sheet_spec.get("col_widths") or [])
        has_header = len(columns) > 0
        row_offset = 1 if has_header else 0  # Excel rows before data rows

        if len(columns) > _MAX_EXCEL_COLS:
            raise ValueError(f"Column count {len(columns)} exceeds Excel OOXML limit ({_MAX_EXCEL_COLS})")
        if len(rows) + row_offset > _MAX_EXCEL_ROWS:
            raise ValueError(f"Row count {len(rows) + row_offset} exceeds Excel OOXML limit ({_MAX_EXCEL_ROWS})")

        # Determine sparse populated row/col extents without dense O(max_row * max_col) loops!
        max_formula_row = max((r + 1 for (r, _) in formulas), default=0)
        max_formula_col = max((c + 1 for (_, c) in formulas), default=0)
        if max_formula_row + row_offset > _MAX_EXCEL_ROWS:
            raise ValueError(
                f"Formula row {max_formula_row + row_offset} exceeds Excel OOXML limit ({_MAX_EXCEL_ROWS})"
            )
        num_data_rows = max(len(rows), max_formula_row)
        max_row_len = max((len(r) for r in rows if isinstance(r, (list, tuple))), default=0)
        if max_row_len > _MAX_EXCEL_COLS:
            raise ValueError(f"Row width {max_row_len} exceeds Excel OOXML limit ({_MAX_EXCEL_COLS})")
        num_cols = max(len(columns), max_row_len, max_formula_col, 1)

        # Track auto-width character counts sparsely per column index
        col_char_widths: Dict[int, float] = {}
        for c_i in range(min(num_cols, max(len(columns), max_row_len, len(explicit_widths)))):
            col_char_widths[c_i] = 10.0

        xml_rows: List[str] = []

        # Optional bold header row on Excel row 1
        if has_header:
            h_cells: List[str] = []
            for c_idx, col_name in enumerate(columns):
                col_txt = str(col_name)
                col_char_widths[c_idx] = max(col_char_widths.get(c_idx, 10.0), min(50.0, len(col_txt) + 4.0))
                ref = f"{_col_index_to_letters(c_idx)}1"
                cell_xml = XlsxExporter._encode_cell_xml(
                    ref,
                    col_txt,
                    formula=None,
                    style_idx=1,
                    shared_strings=shared_strings,
                    force_string=True,
                )
                if cell_xml:
                    h_cells.append(cell_xml)
            xml_rows.append(f'<row r="1">{"".join(h_cells)}</row>')

        # Index sparse formulas & bold cells by row so empty gap rows cost O(0)
        formulas_by_row: Dict[int, Dict[int, str]] = {}
        for (fr, fc), f_str in formulas.items():
            formulas_by_row.setdefault(fr, {})[fc] = f_str
        bold_by_row: Dict[int, set] = {}
        for (br, bc) in bold_cells:
            bold_by_row.setdefault(br, set()).add(bc)

        populated_row_indices = sorted(
            set(range(len(rows))) | set(formulas_by_row.keys()) | set(bold_by_row.keys())
        )

        for r_idx in populated_row_indices:
            excel_row_num = r_idx + 1 + row_offset
            if excel_row_num > _MAX_EXCEL_ROWS:
                raise ValueError(
                    f"Excel row {excel_row_num} exceeds OOXML limit ({_MAX_EXCEL_ROWS})"
                )
            row_vals = rows[r_idx] if r_idx < len(rows) and isinstance(rows[r_idx], (list, tuple)) else []
            row_f_map = formulas_by_row.get(r_idx, {})
            row_b_set = bold_by_row.get(r_idx, set())
            populated_cols = sorted(set(range(len(row_vals))) | set(row_f_map.keys()) | row_b_set)
            row_cells_xml: List[str] = []

            for c_idx in populated_cols:
                val = row_vals[c_idx] if c_idx < len(row_vals) else None
                formula_str = row_f_map.get(c_idx)
                force_str = False
                if formula_str is None and isinstance(val, str) and val.startswith("="):
                    if allow_inline_formulas:
                        formula_str = val
                        val = None
                    else:
                        # Never auto-promote untrusted '=...'' string cells to live <f> formulas!
                        force_str = True
                elif formula_str is not None and isinstance(val, str) and val.startswith("="):
                    val = None

                display_len = len(str(val)) if val is not None else (len(str(formula_str)) if formula_str else 0)
                if display_len > 0:
                    col_char_widths[c_idx] = max(
                        col_char_widths.get(c_idx, 10.0), min(50.0, display_len + 3.0)
                    )

                style_idx = 0
                if c_idx in row_b_set:
                    style_idx = 2
                elif not has_header and r_idx == 0 and sheet_spec.get("style_first_row_as_header"):
                    style_idx = 1

                ref = f"{_col_index_to_letters(c_idx)}{excel_row_num}"
                cell_xml = XlsxExporter._encode_cell_xml(
                    ref,
                    val,
                    formula=formula_str,
                    style_idx=style_idx,
                    shared_strings=shared_strings,
                    force_string=force_str,
                    allow_dangerous_formulas=allow_dangerous_formulas,
                    allowed_sheet_names=allowed_sheet_names,
                )
                if cell_xml:
                    row_cells_xml.append(cell_xml)

            if row_cells_xml:
                xml_rows.append(f'<row r="{excel_row_num}">{"".join(row_cells_xml)}</row>')

        # Freeze panes configuration
        def _safe_freeze_int(raw: Any, default_v: int, hi: int) -> int:
            if raw is None or isinstance(raw, bool):
                return default_v
            try:
                fv = float(raw)
                if not math.isfinite(fv):
                    return default_v
                return max(0, min(hi, int(fv)))
            except (TypeError, ValueError, OverflowError):
                return default_v

        eff_freeze_row = _safe_freeze_int(
            sheet_spec.get("freeze_row", 1 if freeze_header else 0),
            1 if freeze_header else 0,
            _MAX_EXCEL_ROWS - 1,
        )
        eff_freeze_col = _safe_freeze_int(sheet_spec.get("freeze_col", 0), 0, _MAX_EXCEL_COLS - 1)
        tab_sel_attr = ' tabSelected="1"' if tab_selected else ""
        if eff_freeze_row > 0 or eff_freeze_col > 0:
            pane_attrs = []
            if eff_freeze_col > 0:
                pane_attrs.append(f'xSplit="{eff_freeze_col}"')
            if eff_freeze_row > 0:
                pane_attrs.append(f'ySplit="{eff_freeze_row}"')
            top_left = f"{_col_index_to_letters(eff_freeze_col)}{eff_freeze_row + 1}"
            active_pane = (
                "bottomRight"
                if (eff_freeze_row > 0 and eff_freeze_col > 0)
                else ("bottomLeft" if eff_freeze_row > 0 else "topRight")
            )
            pane_attrs.append(f'topLeftCell="{top_left}"')
            pane_attrs.append(f'activePane="{active_pane}"')
            pane_attrs.append('state="frozen"')
            sheet_views_xml = (
                f'<sheetViews><sheetView{tab_sel_attr} workbookViewId="0">'
                f'<pane {" ".join(pane_attrs)}/>'
                "</sheetView></sheetViews>"
            )
        else:
            sheet_views_xml = f'<sheetViews><sheetView{tab_sel_attr} workbookViewId="0"/></sheetViews>'

        # Column widths <cols> (sparse-safe, NaN/Inf guarded)
        cols_entries: List[str] = []
        width_col_indices = sorted(set(col_char_widths.keys()) | set(range(len(explicit_widths))))
        if not width_col_indices:
            width_col_indices = [0]
        for c_idx in width_col_indices:
            w = col_char_widths.get(c_idx, 10.0)
            if c_idx < len(explicit_widths):
                try:
                    ew = float(explicit_widths[c_idx])
                    if math.isfinite(ew):
                        w = ew
                except (TypeError, ValueError, OverflowError) as exc:
                    log_suppressed(_logger, f"Invalid explicit column width for col {c_idx}", exc)
            w_clamped = max(6.0, min(80.0, w)) if math.isfinite(w) else 10.0
            col_1 = c_idx + 1
            cols_entries.append(f'<col min="{col_1}" max="{col_1}" width="{w_clamped:.2f}" customWidth="1"/>')
        cols_xml = f"<cols>{''.join(cols_entries)}</cols>"

        # Optional <conditionalFormatting> blocks
        total_excel_rows = max(1, min(_MAX_EXCEL_ROWS, num_data_rows + row_offset))
        default_start_row = 2 if (has_header and total_excel_rows >= 2) else 1
        default_sqref = f"A{default_start_row}:{_col_index_to_letters(num_cols - 1)}{total_excel_rows}"
        cf_blocks: List[str] = []
        priority = 1
        for rule in rules:
            raw_op = str(rule.get("operator") or rule.get("type") or "gt").strip().lower()
            op = _CF_OPERATOR_MAP.get(raw_op, "greaterThan")
            sqref = str(rule.get("sqref") or rule.get("range") or default_sqref).strip()
            if not _SAFE_SQREF_RE.match(sqref):
                sqref = default_sqref
            thresh = rule.get("formula", rule.get("threshold", 0))
            if isinstance(thresh, float) and not math.isfinite(thresh):
                continue
            if isinstance(thresh, str) and not _try_parse_number(thresh) and not thresh.startswith('"'):
                formula_val = f'"{thresh}"'
            else:
                formula_val = str(thresh)
            if not allow_dangerous_formulas and _is_dangerous_formula(
                formula_val, allowed_sheet_names=allowed_sheet_names
            ):
                _logger.warning(
                    "Skipping dangerous conditionalFormatting formula in sheet %r",
                    sheet_name,
                )
                continue
            argb = _normalize_argb(rule.get("color"))
            dxf_id = len(dxf_colors)
            dxf_colors.append(argb)
            cf_blocks.append(
                f'<conditionalFormatting sqref="{_xml_clean(sqref)}">'
                f'<cfRule type="cellIs" dxfId="{dxf_id}" priority="{priority}" operator="{op}">'
                f"<formula>{_xml_clean(formula_val)}</formula>"
                "</cfRule>"
                "</conditionalFormatting>"
            )
            priority += 1

        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<worksheet xmlns="{_SPREADSHEET_NS}">\n'
            f"  {sheet_views_xml}\n"
            '  <sheetFormatPr defaultRowHeight="15"/>\n'
            f"  {cols_xml}\n"
            f'  <sheetData>{"".join(xml_rows)}</sheetData>\n'
            f'{("  " + "".join(cf_blocks) + chr(10)) if cf_blocks else ""}'
            "</worksheet>"
        )

    @staticmethod
    def export_sheets_to_xlsx(
        sheets: Dict[str, Dict[str, Any]],
        output_path: str,
        freeze_header: bool = True,
        conditional_rules: Optional[Dict[str, Any]] = None,
        allow_dangerous_formulas: bool = False,
    ) -> str:
        """
        Exports one or more sheets to a native multi-sheet OOXML ``.xlsx`` workbook.

        Each sheet dict supports:
            - ``columns``: ``list[str]`` (written as bold styled header row 1)
            - ``rows``: ``list[list[Any]]`` (data rows)
            - ``formulas``: optional ``dict[tuple[int, int], str]`` mapping 0-indexed
              ``(row, col)`` within ``rows`` to formula strings such as ``"=SUM(A2:A10)"``
            - ``col_widths``: optional ``list[float]``
        """
        if not output_path or "\x00" in str(output_path):
            raise ValueError("output_path must be a non-empty valid path")
        if os.path.isdir(output_path):
            raise IsADirectoryError(f"output_path is an existing directory: {output_path}")
        if not output_path.lower().endswith(".xlsx"):
            output_path = f"{output_path}.xlsx"

        if not sheets:
            sheets = {"Sheet1": {"columns": [], "rows": []}}

        shared_strings = _SharedStringsBuilder()
        dxf_colors: List[str] = []
        used_names: set = set()
        sanitized_entries: List[Tuple[str, str, Dict[str, Any]]] = []
        for idx, (orig_name, spec) in enumerate(sheets.items(), start=1):
            clean_name = _sanitize_sheet_name(str(orig_name), used_names, idx)
            sanitized_entries.append((str(orig_name), clean_name, spec if isinstance(spec, dict) else {}))

        allowed_sheet_names: set = set()
        for orig_name, clean_name, _ in sanitized_entries:
            allowed_sheet_names.add(orig_name.strip().lower())
            allowed_sheet_names.add(clean_name.strip().lower())

        worksheet_xmls: List[str] = []
        for idx, (orig_name, clean_name, spec) in enumerate(sanitized_entries):
            rules = XlsxExporter._extract_sheet_rules(orig_name, spec, conditional_rules)
            if not rules and clean_name != orig_name:
                rules = XlsxExporter._extract_sheet_rules(clean_name, spec, conditional_rules)
            ws_xml = XlsxExporter._build_worksheet_xml(
                clean_name,
                spec,
                tab_selected=(idx == 0),
                freeze_header=freeze_header,
                shared_strings=shared_strings,
                rules=rules,
                dxf_colors=dxf_colors,
                allow_dangerous_formulas=allow_dangerous_formulas,
                allowed_sheet_names=allowed_sheet_names,
            )
            worksheet_xmls.append(ws_xml)

        num_sheets = len(sanitized_entries)

        # [Content_Types].xml
        sheet_overrides = "".join(
            f'  <Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>\n'
            for i in range(1, num_sheets + 1)
        )
        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Types xmlns="{_CONTENT_TYPES_NS}">\n'
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            '  <Default Extension="xml" ContentType="application/xml"/>\n'
            '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
            '  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>\n'
            '  <Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>\n'
            f"{sheet_overrides}"
            "</Types>"
        )

        # _rels/.rels
        root_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="{_REL_PKG_NS}">\n'
            f'  <Relationship Id="rId1" Type="{_REL_DOC_NS}/officeDocument" Target="xl/workbook.xml"/>\n'
            "</Relationships>"
        )

        # xl/workbook.xml & xl/_rels/workbook.xml.rels
        wb_sheet_nodes = []
        wb_rel_nodes = []
        for idx, (_, clean_name, _) in enumerate(sanitized_entries, start=1):
            wb_sheet_nodes.append(
                f'    <sheet name="{_xml_clean(clean_name)}" sheetId="{idx}" r:id="rId{idx}"/>'
            )
            wb_rel_nodes.append(
                f'  <Relationship Id="rId{idx}" Type="{_REL_DOC_NS}/worksheet" Target="worksheets/sheet{idx}.xml"/>'
            )
        styles_rid = num_sheets + 1
        ss_rid = num_sheets + 2
        wb_rel_nodes.append(
            f'  <Relationship Id="rId{styles_rid}" Type="{_REL_DOC_NS}/styles" Target="styles.xml"/>'
        )
        wb_rel_nodes.append(
            f'  <Relationship Id="rId{ss_rid}" Type="{_REL_DOC_NS}/sharedStrings" Target="sharedStrings.xml"/>'
        )

        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<workbook xmlns="{_SPREADSHEET_NS}" xmlns:r="{_REL_DOC_NS}">\n'
            "  <sheets>\n"
            + "\n".join(wb_sheet_nodes) + "\n"
            "  </sheets>\n"
            "</workbook>"
        )
        wb_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="{_REL_PKG_NS}">\n'
            + "\n".join(wb_rel_nodes) + "\n"
            "</Relationships>"
        )

        styles_xml = XlsxExporter._build_styles_xml(dxf_colors)
        shared_strings_xml = shared_strings.to_xml()

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types_xml)
            zf.writestr("_rels/.rels", root_rels_xml)
            zf.writestr("xl/workbook.xml", workbook_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
            zf.writestr("xl/styles.xml", styles_xml)
            zf.writestr("xl/sharedStrings.xml", shared_strings_xml)
            for idx, ws_xml in enumerate(worksheet_xmls, start=1):
                zf.writestr(f"xl/worksheets/sheet{idx}.xml", ws_xml)

        parent_dir = os.path.dirname(os.path.abspath(output_path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        atomic_write_bytes(output_path, buf.getvalue())
        return output_path

    @staticmethod
    def export_workbook_to_xlsx(
        workbook: Any,
        output_path: str,
        freeze_header: bool = True,
        allow_dangerous_formulas: bool = False,
    ) -> str:
        """
        Exports a ``CalcWorkbook`` to native OOXML ``.xlsx`` preserving EVERY sheet,
        EVERY live ``<f>`` formula, cached evaluated ``<v>`` values, bold styles,
        freeze panes, auto-sized column widths, and conditional formatting rules.
        """
        # Always refresh formula caches before exporting so upstream edits never emit stale <v> values
        has_formulas = any(
            cell.formula
            for sheet in workbook.sheets.values()
            for cell in sheet._grid.values()
        )
        if has_formulas and hasattr(workbook, "evaluate_all"):
            workbook.evaluate_all()

        sheets_payload: Dict[str, Dict[str, Any]] = {}
        for s_name, sheet in workbook.sheets.items():
            max_r = max(sheet.max_row, 0)
            max_c = max(sheet.max_col, 0)
            for (r, c) in sheet._grid.keys():
                if r + 1 > max_r:
                    max_r = r + 1
                if c + 1 > max_c:
                    max_c = c + 1

            # Inspect row 0 to see whether it is a pure string header row
            row0_cells = [sheet.get_cell(0, c) for c in range(max_c)]
            row0_nonempty = [c for c in row0_cells if c is not None and (c.value is not None or c.formula)]
            row0_is_header = (
                bool(row0_nonempty)
                and all(not c.formula for c in row0_nonempty)
                and all(isinstance(c.value, str) and _try_parse_number(c.value) is None for c in row0_nonempty)
            )

            rows_data: List[List[Any]] = []
            formulas: Dict[Tuple[int, int], str] = {}
            bold_cells: List[Tuple[int, int]] = []

            if row0_is_header:
                columns = [
                    str(row0_cells[c].value) if (row0_cells[c] is not None and row0_cells[c].value is not None) else ""
                    for c in range(max_c)
                ]
                for r in range(1, max_r):
                    row_vals: List[Any] = []
                    for c in range(max_c):
                        cell = sheet.get_cell(r, c)
                        if cell is None:
                            row_vals.append(None)
                        else:
                            row_vals.append(cell.value)
                            if cell.formula:
                                f_txt = cell.formula if cell.formula.startswith("=") else f"={cell.formula}"
                                formulas[(r - 1, c)] = f_txt
                            if cell.bold:
                                bold_cells.append((r - 1, c))
                    rows_data.append(row_vals)
            else:
                columns = []
                for r in range(max_r):
                    row_vals = []
                    for c in range(max_c):
                        cell = sheet.get_cell(r, c)
                        if cell is None:
                            row_vals.append(None)
                        else:
                            row_vals.append(cell.value)
                            if cell.formula:
                                f_txt = cell.formula if cell.formula.startswith("=") else f"={cell.formula}"
                                formulas[(r, c)] = f_txt
                            if cell.bold:
                                bold_cells.append((r, c))
                    rows_data.append(row_vals)

            freeze_r = int(getattr(sheet, "freeze_row", 0) or 0)
            freeze_c = int(getattr(sheet, "freeze_col", 0) or 0)
            if freeze_r == 0 and freeze_header:
                freeze_r = 1

            sheets_payload[s_name] = {
                "columns": columns,
                "rows": rows_data,
                "formulas": formulas,
                "allow_inline_formulas": False,
                "bold_cells": bold_cells,
                "freeze_row": freeze_r,
                "freeze_col": freeze_c,
                "conditional_rules": list(getattr(sheet, "conditional_rules", []) or []),
            }

        return XlsxExporter.export_sheets_to_xlsx(
            sheets_payload,
            output_path,
            freeze_header=freeze_header,
            allow_dangerous_formulas=allow_dangerous_formulas,
        )

    @staticmethod
    def export_datasets_to_xlsx(
        datasets: Dict[str, "TabularDataset"],
        output_path: str,
        freeze_header: bool = True,
        allow_dangerous_formulas: bool = False,
    ) -> str:
        """Exports a mapping of ``{sheet_name: TabularDataset}`` to a multi-sheet ``.xlsx`` file."""
        sheets_payload: Dict[str, Dict[str, Any]] = {}
        for name, ds in (datasets or {}).items():
            if ds is None:
                continue
            sheets_payload[str(name or ds.name or "Sheet")] = {
                "columns": list(ds.columns),
                "rows": [list(r) for r in ds.rows],
            }
        return XlsxExporter.export_sheets_to_xlsx(
            sheets_payload,
            output_path,
            freeze_header=freeze_header,
            allow_dangerous_formulas=allow_dangerous_formulas,
        )

    @staticmethod
    def _parse_xlsx_internal(xlsx_path: str) -> List[Dict[str, Any]]:
        """Low-level secure OOXML parser returning raw per-sheet grids, cell types, and formulas."""
        if not xlsx_path or not os.path.isfile(xlsx_path):
            raise FileNotFoundError(f"Excel file not found: {xlsx_path}")

        parsed_sheets: List[Dict[str, Any]] = []
        budget = [0]
        try:
            zf_ctx = zipfile.ZipFile(xlsx_path, "r")
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Corrupt or unreadable XLSX archive {os.path.basename(xlsx_path)!r}: {exc}") from exc

        with zf_ctx as zf:
            try:
                infos = zf.infolist()
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
                raise ValueError(f"Corrupt XLSX archive directory in {os.path.basename(xlsx_path)!r}: {exc}") from exc

            if len(infos) > _MAX_ZIP_FILES:
                raise ValueError(f"XLSX archive contains too many entries ({len(infos)} > {_MAX_ZIP_FILES}).")

            # Pre-flight validate all archive paths, reject symlinks and normalized-duplicate paths,
            # and screen EVERY .xml / .rels member with multi-encoding XXE guard BEFORE ET.fromstring.
            seen_norm_paths: set = set()
            xml_cache: Dict[str, bytes] = {}
            for info in infos:
                raw_name = info.filename
                if "\x00" in raw_name:
                    raise ValueError(f"Unsafe NUL byte in XLSX archive member: {raw_name!r}")
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    raise ValueError(f"Unsafe symlink entry in XLSX archive: {raw_name!r}")
                norm_slashes = raw_name.replace("\\", "/")
                if norm_slashes.startswith("/") or re.match(r"^[A-Za-z]:", norm_slashes):
                    raise ValueError(f"Unsafe absolute path in XLSX archive: {raw_name!r}")
                if ".." in norm_slashes.split("/"):
                    raise ValueError(f"Path traversal detected in XLSX archive member: {raw_name!r}")
                if info.is_dir():
                    continue
                dup_key = posixpath.normpath(norm_slashes).lstrip("/").lower()
                if dup_key in seen_norm_paths:
                    raise ValueError(f"Duplicate ZIP archive member blocked in XLSX: {raw_name!r}")
                seen_norm_paths.add(dup_key)
                _validate_zip_member_path(raw_name)
                if raw_name.lower().endswith((".xml", ".rels")):
                    xml_cache[raw_name] = _safe_read_zip_member(zf, raw_name, budget=budget)

            namelist = set(zf.namelist())

            def _get_xml_bytes(member: str) -> bytes:
                if member in xml_cache:
                    raw = xml_cache[member]
                else:
                    raw = _safe_read_zip_member(zf, member, budget=budget, force_xxe_check=True)
                    xml_cache[member] = raw
                _assert_no_xml_xxe(raw, member)
                return raw

            def _parse_xml_member(member: str) -> ET.Element:
                raw_bytes = _get_xml_bytes(member)
                _assert_no_xml_xxe(raw_bytes, member)
                try:
                    return ET.fromstring(raw_bytes)
                except ET.ParseError as exc:
                    raise ValueError(f"Malformed XML in XLSX archive member {member!r}: {exc}") from exc

            # 1. Shared strings table
            shared_strings: List[str] = []
            if "xl/sharedStrings.xml" in namelist:
                ss_root = _parse_xml_member("xl/sharedStrings.xml")
                for si in ss_root.findall(".//{*}si"):
                    parts = [t.text or "" for t in si.findall(".//{*}t")]
                    shared_strings.append("".join(parts))

            # 2. Workbook sheet list & relationships
            sheet_entries: List[Tuple[str, str]] = []
            rel_map: Dict[str, str] = {}
            if "xl/_rels/workbook.xml.rels" in namelist:
                rel_root = _parse_xml_member("xl/_rels/workbook.xml.rels")
                for rel in rel_root.findall(".//{*}Relationship"):
                    rid = rel.attrib.get("Id")
                    target = rel.attrib.get("Target")
                    t_mode = (rel.attrib.get("TargetMode") or "").strip().lower()
                    if rid and target:
                        rel_map[rid] = target
                        if t_mode != "external" and "\\" not in target and "\x00" not in target and ".." not in target.split("/"):
                            cand_rel = (
                                target.lstrip("/")
                                if target.lstrip("/").startswith("xl/")
                                else posixpath.join("xl", target.lstrip("/"))
                            )
                            try:
                                norm_rel = _validate_zip_member_path(cand_rel, required_prefix="xl/")
                            except ValueError:
                                norm_rel = ""
                            if norm_rel and norm_rel in namelist and norm_rel not in xml_cache:
                                _get_xml_bytes(norm_rel)

            if "xl/workbook.xml" in namelist:
                wb_root = _parse_xml_member("xl/workbook.xml")
                for idx, s_el in enumerate(wb_root.findall(".//{*}sheet"), start=1):
                    s_name = s_el.attrib.get("name", f"Sheet{idx}")
                    rid = s_el.attrib.get(f"{{{_REL_DOC_NS}}}id")
                    target = rel_map.get(rid or "")
                    if target:
                        if "\\" in target or "\x00" in target or ".." in target.split("/"):
                            raise ValueError(f"Unsafe worksheet relationship target: {target!r}")
                        cand = (
                            target.lstrip("/")
                            if target.lstrip("/").startswith("xl/")
                            else posixpath.join("xl", target.lstrip("/"))
                        )
                        sheet_path = _validate_zip_member_path(cand, required_prefix="xl/")
                    else:
                        sheet_path = f"xl/worksheets/sheet{idx}.xml"
                    if sheet_path in namelist:
                        sheet_entries.append((s_name, sheet_path))

            if not sheet_entries:
                for member in sorted(namelist):
                    if member.startswith("xl/worksheets/sheet") and member.endswith(".xml"):
                        sheet_entries.append((os.path.splitext(os.path.basename(member))[0], member))

            # 3. Parse each worksheet XML
            for s_name, sheet_path in sheet_entries:
                ws_root = _parse_xml_member(sheet_path)
                freeze_row = 0
                freeze_col = 0
                pane_el = ws_root.find(".//{*}pane")
                if pane_el is not None and pane_el.attrib.get("state") == "frozen":
                    try:
                        y_fv = float(pane_el.attrib.get("ySplit", "0"))
                        if math.isfinite(y_fv):
                            freeze_row = max(0, min(_MAX_EXCEL_ROWS, int(y_fv)))
                    except (ValueError, OverflowError, TypeError) as exc:
                        log_suppressed(_logger, f"Invalid ySplit in {sheet_path}", exc)
                    try:
                        x_fv = float(pane_el.attrib.get("xSplit", "0"))
                        if math.isfinite(x_fv):
                            freeze_col = max(0, min(_MAX_EXCEL_COLS, int(x_fv)))
                    except (ValueError, OverflowError, TypeError) as exc:
                        log_suppressed(_logger, f"Invalid xSplit in {sheet_path}", exc)

                cells: Dict[Tuple[int, int], Any] = {}
                cell_types: Dict[Tuple[int, int], str] = {}
                formulas: Dict[Tuple[int, int], str] = {}
                max_row_idx = -1
                max_col_idx = -1

                seq_row = 0
                for row_el in ws_root.findall(".//{*}row"):
                    r_attr = row_el.attrib.get("r")
                    if r_attr and r_attr.isascii() and r_attr.isdigit():
                        row_idx = int(r_attr) - 1
                    else:
                        row_idx = seq_row
                    seq_row = row_idx + 1

                    seq_col = 0
                    for c_el in row_el.findall("./{*}c"):
                        ref = c_el.attrib.get("r", "")
                        m = _CELL_REF_RE.match(ref)
                        if m:
                            col_idx = _col_letters_to_index(m.group(1))
                            row_idx = int(m.group(2)) - 1
                        else:
                            col_idx = seq_col
                        seq_col = col_idx + 1

                        if row_idx < 0 or col_idx < 0 or row_idx >= _MAX_EXCEL_ROWS or col_idx >= _MAX_EXCEL_COLS:
                            raise ValueError(
                                f"Cell coordinate ({row_idx}, {col_idx}) in {sheet_path} exceeds Excel OOXML limits"
                            )

                        if row_idx > max_row_idx:
                            max_row_idx = row_idx
                        if col_idx > max_col_idx:
                            max_col_idx = col_idx

                        c_type = c_el.attrib.get("t", "n")
                        cell_types[(row_idx, col_idx)] = c_type

                        f_el = c_el.find("./{*}f")
                        if f_el is not None and f_el.text is not None and f_el.text.strip():
                            f_text = f_el.text.strip()
                            formulas[(row_idx, col_idx)] = f_text if f_text.startswith("=") else f"={f_text}"

                        v_el = c_el.find("./{*}v")
                        raw_v = v_el.text if (v_el is not None and v_el.text is not None) else ""

                        if c_type == "s":
                            try:
                                s_idx = int(raw_v)
                                val: Any = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                            except (ValueError, IndexError) as exc:
                                log_suppressed(_logger, f"Invalid sharedStrings index {raw_v!r} in {sheet_path}", exc)
                                val = raw_v
                        elif c_type == "inlineStr":
                            t_parts = [t.text or "" for t in c_el.findall(".//{*}t")]
                            val = "".join(t_parts)
                        elif c_type == "b":
                            val = raw_v == "1"
                        elif c_type in ("str", "e"):
                            val = raw_v
                        else:
                            if raw_v == "":
                                val = None
                            else:
                                parsed_n = _try_parse_number(raw_v)
                                val = parsed_n if parsed_n is not None else raw_v

                        cells[(row_idx, col_idx)] = val

                parsed_sheets.append({
                    "name": s_name,
                    "max_row": max_row_idx + 1 if max_row_idx >= 0 else 0,
                    "max_col": max_col_idx + 1 if max_col_idx >= 0 else 0,
                    "cells": cells,
                    "cell_types": cell_types,
                    "formulas": formulas,
                    "freeze_row": freeze_row,
                    "freeze_col": freeze_col,
                })

        return parsed_sheets

    @staticmethod
    def import_xlsx_raw(xlsx_path: str) -> Dict[str, Dict[str, Any]]:
        """Returns unshifted 0-indexed sheet dicts preserving exact cell coordinates and formulas."""
        raw_list = XlsxExporter._parse_xlsx_internal(xlsx_path)
        out: Dict[str, Dict[str, Any]] = {}
        used: set = set()
        for idx, entry in enumerate(raw_list, start=1):
            orig_name = str(entry["name"] or f"Sheet{idx}")
            key = orig_name
            if key.lower() in used:
                key = _sanitize_sheet_name(orig_name, used, idx)
            else:
                used.add(key.lower())
            out[key] = entry
        return out

    @staticmethod
    def import_xlsx_sheets(xlsx_path: str) -> Dict[str, Dict[str, Any]]:
        """
        Parses a multi-sheet ``.xlsx`` workbook into ``{sheet_name: {columns, rows, formulas}}``
        preserving shared strings, inline strings, booleans, numeric values, and live ``<f>``
        formula strings (prefixed with ``=``).
        """
        raw_list = XlsxExporter._parse_xlsx_internal(xlsx_path)
        result: Dict[str, Dict[str, Any]] = {}
        used: set = set()

        for idx, entry in enumerate(raw_list, start=1):
            orig_name = str(entry["name"] or f"Sheet{idx}")
            s_name = _sanitize_sheet_name(orig_name, used, idx) if orig_name.lower() in used else orig_name
            used.add(s_name.lower())
            max_r = entry["max_row"]
            max_c = entry["max_col"]
            cells: Dict[Tuple[int, int], Any] = entry["cells"]
            cell_types: Dict[Tuple[int, int], str] = entry["cell_types"]
            raw_formulas: Dict[Tuple[int, int], str] = entry["formulas"]

            if max_r == 0 or max_c == 0:
                result[s_name] = {"columns": [], "rows": [], "formulas": {}}
                continue

            dense_cells = max_r * max_c
            if dense_cells > _MAX_IMPORT_DENSE_CELLS or (
                len(cells) > 0 and dense_cells > max(50_000, len(cells) * 1000)
            ):
                raise ValueError(
                    f"Worksheet {s_name!r} dimensions ({max_r}x{max_c} = {dense_cells:,} cells "
                    f"from {len(cells):,} populated) exceed safe dense import limit"
                )

            grid: List[List[Any]] = [
                [cells.get((r, c), None) for c in range(max_c)]
                for r in range(max_r)
            ]

            # Treat row 0 as header row iff it has no formulas and every non-empty cell is a string
            row0_has_formula = any(r == 0 for (r, _) in raw_formulas.keys())
            row0_nonempty_cols = [c for c in range(max_c) if cells.get((0, c)) not in (None, "")]
            row0_all_strings = bool(row0_nonempty_cols) and all(
                cell_types.get((0, c)) in ("s", "inlineStr", "str") for c in row0_nonempty_cols
            )

            if not row0_has_formula and row0_all_strings:
                columns = [
                    str(grid[0][c]) if grid[0][c] not in (None, "") else f"Col_{c + 1}"
                    for c in range(max_c)
                ]
                rows = grid[1:]
                formulas = {
                    (r - 1, c): f_str
                    for (r, c), f_str in raw_formulas.items()
                    if r >= 1
                }
            else:
                columns = []
                rows = grid
                formulas = dict(raw_formulas)

            result[s_name] = {
                "columns": columns,
                "rows": rows,
                "formulas": formulas,
            }

        return result


__all__ = ["XlsxExporter"]
