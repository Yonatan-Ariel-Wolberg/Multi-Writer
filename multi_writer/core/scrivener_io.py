"""
Multi-Writer — Native Scrivener 2/3 (.scriv / .scrivx + RTF) Importer & Exporter
======================================================================
Module:       multi_writer.core.scrivener_io
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (optional `defusedxml` for hardened XML parsing)

Purpose:
    Provides a 100% offline, pure-Python MIT implementation of:
      1. Lossless bidirectional RTF 1.x <-> Markdown conversion
         (`rtf_to_markdown`, `markdown_to_rtf`) with nested brace-group state
         stacks, destination skipping (`\\fonttbl`, `\\colortbl`, `\\stylesheet`,
         `\\info`, `\\header`, `\\footer`, `\\*\\...`), cp1252/latin-1 hex
         escapes (`\\'xx`), signed 16-bit & surrogate-pair Unicode escapes
         (`\\uN?` with `\\ucN` skip tracking), and typographic symbols.
      2. Native Scrivener 2 (`Files/Docs/<ID>.rtf`, `<ID>_synopsis.txt`,
         `<ID>_notes.rtf`) and Scrivener 3 (`Files/Data/<UUID>/content.rtf`,
         `synopsis.txt`, `notes.rtf`) `.scriv` bundle import via
         `ScrivenerImporter.import_scriv()`.
      3. Standards-compliant Scrivener 3 `.scriv` bundle export via
         `ScrivenerExporter.export_scriv()` using `atomic_write` for every file.

Key Invariants & Design Notes:
    - Strict `os.path.realpath()` + `os.path.commonpath()` containment guard
      on every `.scrivx`, UUID, and numeric ID path lookup rejects `../`,
      absolute paths, NUL bytes, and symlink escapes before any disk read.
    - XML parsing prefers `defusedxml` when installed and otherwise explicitly
      rejects `<!DOCTYPE` / `<!ENTITY` declarations to prevent XXE and Billion
      Laughs entity-expansion attacks.
    - Pre-flight tree validation runs before mutating `project` so a hostile
      `.scrivx` bundle never leaves partial items behind.
    - Export is strictly read-only on `project` (`update_cache=False`) and
      persists every file atomically via `atomic_write`.
    - Zero silent `except ...: pass` handlers anywhere in this module.
"""

from __future__ import annotations

import os
import re
import time
import uuid
import xml.etree.ElementTree as _stdlib_ET
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    import defusedxml.ElementTree as _safe_ET
except ImportError:
    _safe_ET = None

from .logging_utils import get_logger, log_suppressed
from .recovery import atomic_write
from .security import PathSecurity, SecurityError

_logger = get_logger("core.scrivener_io")

# XML 1.0 illegal control characters (strip on export so XML is always well-formed)
_ILLEGAL_XML_1_0_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")

# Strict UUID shape used when deciding whether an existing BinderItem.id can be reused as a Scrivener 3 UUID
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

# Maximum recursion depth when parsing binder trees (guards against deeply nested DoS XML)
_MAX_BINDER_DEPTH = 64

# Named RTF destinations whose text payload is metadata/formatting and must be skipped
_RTF_SKIP_DESTINATIONS: Set[str] = {
    "fonttbl",
    "colortbl",
    "stylesheet",
    "info",
    "header",
    "headerl",
    "headerr",
    "headerf",
    "footer",
    "footerl",
    "footerr",
    "footerf",
    "pict",
    "object",
    "objdata",
    "objclass",
    "fldinst",
    "datafield",
    "listtable",
    "listoverridetable",
    "revtbl",
    "rsidtbl",
    "generator",
    "mmathPr",
    "themedata",
    "colorschememapping",
    "latentstyles",
    "datastore",
    "xmlnstbl",
    "pgdsctbl",
    "pntxta",
    "pntxtb",
    "bkmkstart",
    "bkmkend",
    "xe",
    "tc",
    "rxe",
    "title",
    "subject",
    "author",
    "manager",
    "company",
    "operator",
    "category",
    "keywords",
    "comment",
    "doccomm",
    "hlinkbase",
    "creatim",
    "revtim",
    "printim",
    "buptim",
    "vern",
    "nofpages",
    "nofwords",
    "nofchars",
    "nofcharsws",
    "filetbl",
    "nonshppict",
    "shppict",
    "shpinst",
    "ftnsep",
    "ftnsepc",
    "aftnsep",
    "aftnsepc",
    "pnseclvl",
    "listlevel",
    "leveltext",
    "levelnumbers",
}

# Named RTF control words mapping directly to Unicode characters
_RTF_CHAR_WORDS: Dict[str, str] = {
    "tab": "\t",
    "emdash": "\u2014",
    "endash": "\u2013",
    "emspace": "\u2003",
    "enspace": "\u2002",
    "qmspace": "\u2005",
    "bullet": "\u2022",
    "lquote": "\u2018",
    "rquote": "\u2019",
    "ldblquote": "\u201c",
    "rdblquote": "\u201d",
}

# Windows codepage number -> Python codec name
_CODEPAGE_MAP: Dict[int, str] = {
    437: "cp437",
    850: "cp850",
    874: "cp874",
    932: "cp932",
    936: "gbk",
    949: "cp949",
    950: "big5",
    1250: "cp1250",
    1251: "cp1251",
    1252: "cp1252",
    1253: "cp1253",
    1254: "cp1254",
    1255: "cp1255",
    1256: "cp1256",
    1257: "cp1257",
    1258: "cp1258",
    10000: "mac_roman",
    65001: "utf-8",
}

# Default Scrivener label palette (RGB floats 0.0-1.0)
_DEFAULT_LABEL_COLORS: Dict[str, str] = {
    "Idea": "0.90 0.72 0.20",
    "Chapter": "0.24 0.50 0.85",
    "Scene": "0.22 0.68 0.45",
    "Important": "0.85 0.28 0.28",
    "Note": "0.60 0.45 0.80",
    "Part": "0.20 0.35 0.65",
}

_DEFAULT_STATUS_ORDER: Tuple[str, ...] = (
    "To Do",
    "In Progress",
    "First Draft",
    "Revised",
    "Final",
)

# Inline Markdown token pattern (ordered by precedence)
_INLINE_MD_RE = re.compile(
    r"(?P<code>`[^`\n]+`)"
    r"|(?P<bolditalic>\*\*\*(?=\S)(?P<bi_inner>.+?)(?<=\S)\*\*\*)"
    r"|(?P<bold>\*\*(?=\S)(?P<b_star>.+?)(?<=\S)\*\*|__(?=\S)(?P<b_under>.+?)(?<=\S)__)"
    r"|(?P<italic>(?<!\*)\*(?!\*)(?=\S)(?P<i_star>.+?)(?<=\S)(?<!\*)\*(?!\*)"
    r"|(?<!\w)_(?!_)(?=\S)(?P<i_under>.+?)(?<=\S)(?<!_)_(?!\w))"
)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_BLOCKQUOTE_RE = re.compile(r"^>\s?(.*)$")
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_ORDERED_RE = re.compile(r"^(\s*)(\d+)\.\s+(.*)$")
_FENCE_RE = re.compile(r"^```")


# ----------------------------------------------------------------------
# Internal Helpers: XML Safety, Containment & Text Sanitization
# ----------------------------------------------------------------------

def _sanitize_xml_text(value: Any) -> str:
    """Strip characters forbidden by XML 1.0 so generated `.scrivx` XML is always parseable."""
    if value is None:
        return ""
    return _ILLEGAL_XML_1_0_RE.sub("", str(value))


def _parse_xml_safe(raw_xml: str) -> _stdlib_ET.Element:
    """Parse XML safely while blocking DTD/XXE/Billion-Laughs entity declarations."""
    if re.search(r"<!\s*(?:ENTITY|DOCTYPE)\b", raw_xml, re.IGNORECASE):
        raise SecurityError("XML DOCTYPE/ENTITY declarations are rejected for security.")
    if _safe_ET is not None:
        try:
            return _safe_ET.fromstring(raw_xml)
        except Exception as exc:
            # Map defusedxml security exceptions uniformly to SecurityError
            exc_name = type(exc).__name__
            if "Forbidden" in exc_name or "Entities" in exc_name or "External" in exc_name or "DTD" in exc_name:
                raise SecurityError(f"Unsafe XML construct blocked ({exc_name}): {exc}") from exc
            raise
    return _stdlib_ET.fromstring(raw_xml)


def _safe_int(value: Any, default: int = 0) -> int:
    """Convert numeric values safely without accepting booleans."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(round(float(str(value).strip())))
    except (TypeError, ValueError):
        return default


def _read_project_text_readonly(project: Any, item_id: str) -> str:
    """Read document text from MultiWriterProject without mutating `_text_hash_cache`."""
    try:
        return project.get_text(item_id, update_cache=False) or ""
    except TypeError:
        return project.get_text(item_id) or ""


def _assert_contained_path(base_dir: str, *rel_parts: str, context: str = "Scrivener path") -> str:
    """
    Enforce strict `os.path.realpath` + `os.path.commonpath` containment under `base_dir`.

    Rejects:
      - NUL bytes
      - Absolute path components or Windows drive prefixes
      - Parent traversal (`..`) escaping `base_dir`
      - Symlinks whose resolved target escapes `base_dir`
    """
    real_base = os.path.realpath(base_dir)
    cleaned_parts: List[str] = []
    for part in rel_parts:
        s = str(part)
        if "\x00" in s:
            raise SecurityError(f"NUL byte detected in {context}: {s!r}")
        if s.startswith(("/", "\\")) or (len(s) >= 2 and s[1] == ":"):
            raise SecurityError(f"Absolute path rejected in {context}: {s!r}")
        cleaned_parts.append(s)

    joined = os.path.join(real_base, *cleaned_parts)
    real_target = os.path.realpath(joined)
    try:
        common = os.path.commonpath([real_base, real_target])
    except ValueError as exc:
        raise SecurityError(f"Cross-drive path traversal rejected in {context}: {real_target!r}") from exc

    if common != real_base:
        raise SecurityError(
            f"Path containment violation in {context}: resolved target escapes bundle root."
        )
    return real_target


def _validate_scriv_identifier(raw_id: str, attr_name: str = "UUID") -> str:
    """
    Validate a Scrivener BinderItem UUID or numeric ID strictly before using it in any path.
    Blocks `..`, path separators, drive colons, NUL bytes, and dot-only names.
    """
    ident = str(raw_id or "").strip()
    if not ident:
        return ""
    if (
        "\x00" in ident
        or "/" in ident
        or "\\" in ident
        or ":" in ident
        or ".." in ident
        or ident in (".", "..")
    ):
        raise SecurityError(
            f"Hostile Scrivener {attr_name} identifier rejected by containment guard: {ident!r}"
        )
    return ident


def _decode_bytes_with_codepage(raw_bytes: bytes, codepage: str) -> str:
    """Decode RTF hex-escape byte runs using active codepage with safe cp1252/latin-1 fallback."""
    if not raw_bytes:
        return ""
    try:
        return raw_bytes.decode(codepage)
    except (LookupError, UnicodeDecodeError):
        if codepage != "cp1252":
            try:
                return raw_bytes.decode("cp1252")
            except UnicodeDecodeError as exc:
                log_suppressed(_logger, f"RTF cp1252 decode fallback needed for {codepage}", exc)
        return raw_bytes.decode("latin-1", errors="replace")


# ----------------------------------------------------------------------
# 1. Pure-Python RTF <-> Markdown Converter
# ----------------------------------------------------------------------

@dataclass
class _RtfState:
    uc: int = 1
    bold: bool = False
    italic: bool = False
    skip: bool = False
    font_id: int = 0
    in_fonttbl: bool = False
    in_stylesheet: bool = False


@dataclass
class _RtfParagraph:
    runs: List[Tuple[str, bool, bool, bool]] = field(default_factory=list)
    heading_level: int = 0
    is_quote: bool = False


def _format_styled_run(text: str, bold: bool, italic: bool, code: bool) -> str:
    """Format a single styled text span into valid Markdown, hoisting outer spaces outside delimiters."""
    if not text:
        return ""
    if not (bold or italic or code):
        return text
    if not text.strip():
        return text

    # Preserve leading/trailing whitespace outside emphasis/code markers
    m_lead = re.match(r"^(\s*)", text)
    m_trail = re.search(r"(\s*)$", text)
    lead = m_lead.group(1) if m_lead else ""
    trail = m_trail.group(1) if m_trail else ""
    core_end = len(text) - len(trail) if trail else len(text)
    core = text[len(lead):core_end]
    if not core:
        return text

    if code:
        # Handle embedded backticks cleanly via double-backtick fence if needed
        if "`" in core:
            return f"{lead}`` {core} ``{trail}"
        return f"{lead}`{core}`{trail}"
    if bold and italic:
        return f"{lead}***{core}***{trail}"
    if bold:
        return f"{lead}**{core}**{trail}"
    if italic:
        return f"{lead}*{core}*{trail}"
    return text


def _render_rtf_paragraph(para: _RtfParagraph) -> Tuple[str, str]:
    """
    Render a collected `_RtfParagraph` into `(kind, markdown_line)` where
    `kind` is one of `'empty'`, `'heading'`, `'quote'`, `'bullet'`, `'ordered'`, `'para'`.
    """
    # Merge adjacent runs that share identical formatting flags
    merged: List[Tuple[str, bool, bool, bool]] = []
    for txt, b, it, cd in para.runs:
        if not txt:
            continue
        if merged and merged[-1][1:] == (b, it, cd):
            merged[-1] = (merged[-1][0] + txt, b, it, cd)
        else:
            merged.append((txt, b, it, cd))

    if not merged:
        return ("empty", "")

    # For styled headings (\s1..\s6), omit redundant outer **...** when the entire heading is bold
    if para.heading_level > 0:
        non_ws = [r for r in merged if r[0].strip()]
        all_bold = bool(non_ws) and all(r[1] for r in non_ws)
        parts: List[str] = []
        for txt, b, it, cd in merged:
            eff_bold = False if all_bold else b
            parts.append(_format_styled_run(txt, eff_bold, it, cd))
        line = "".join(parts).strip()
        if not line:
            return ("empty", "")
        hashes = "#" * max(1, min(6, para.heading_level))
        return ("heading", f"{hashes} {line}")

    # Detect bullet-list paragraphs emitted via \bullet\tab or \'b7\tab / \'95\tab
    first_text = merged[0][0]
    bullet_prefixes = ("\u2022\t", "\u00b7\t")
    for bp in bullet_prefixes:
        if first_text.startswith(bp):
            merged[0] = (first_text[len(bp):], merged[0][1], merged[0][2], merged[0][3])
            content = "".join(_format_styled_run(t, b, it, cd) for t, b, it, cd in merged).strip()
            return ("bullet", f"- {content}" if content else "")

    # Detect ordered-list paragraphs emitted via "1.\t..."
    m_ord = re.match(r"^(\d+)\.\t(.*)$", first_text, re.DOTALL)
    if m_ord:
        num = m_ord.group(1)
        merged[0] = (m_ord.group(2), merged[0][1], merged[0][2], merged[0][3])
        content = "".join(_format_styled_run(t, b, it, cd) for t, b, it, cd in merged).strip()
        return ("ordered", f"{num}. {content}" if content else "")

    # Render inline lines (split on soft line breaks \n from \line)
    rendered_raw = "".join(_format_styled_run(t, b, it, cd) for t, b, it, cd in merged)
    sublines = [ln.rstrip(" ") for ln in rendered_raw.split("\n")]
    cleaned = "\n".join(sublines).strip()
    if not cleaned:
        return ("empty", "")

    if para.is_quote:
        q_lines = [f"> {ln.strip()}" if ln.strip() else ">" for ln in cleaned.split("\n")]
        return ("quote", "\n".join(q_lines))

    return ("para", cleaned)


def rtf_to_markdown(rtf_text: Any) -> str:
    """
    Pure-Python lossless RTF 1.x -> Markdown converter (MIT, stdlib only).

    Handles:
      - Nested `{...}` brace groups with full formatting state stack
      - Destination/metadata group skipping (`\\fonttbl`, `\\colortbl`,
        `\\stylesheet`, `\\info`, `\\header`, `\\footer`, `\\*\\...`, etc.)
      - Codepage-aware `\\'xx` hex escapes (cp1252 / latin-1 / utf-8 / mac_roman)
      - `\\uN` Unicode codepoints including negative signed 16-bit values,
        UTF-16 surrogate pairs, and `\\ucN` replacement-character counts
      - `\\par`, `\\line`, `\\\\\\n` (Cocoa paragraph break), `\\tab`
      - `\\b`/`\\b0` bold, `\\i`/`\\i0` italic, monospace inline code spans
      - `\\emdash`, `\\endash`, `\\lquote`, `\\rquote`, `\\ldblquote`, `\\rdblquote`
      - Clean Markdown paragraph, heading, blockquote, and list normalization
    """
    if rtf_text is None:
        return ""
    if isinstance(rtf_text, bytes):
        text = rtf_text.decode("latin-1", errors="replace")
    else:
        text = str(rtf_text)

    if text.startswith("\ufeff"):
        text = text[1:]

    stripped = text.lstrip()
    if not stripped:
        return ""
    if not stripped.startswith("{\\rtf"):
        return text.replace("\r\n", "\n").replace("\r", "\n").strip()

    n = len(text)
    i = 0
    stack: List[_RtfState] = []
    state = _RtfState()
    codepage = "cp1252"
    default_font = 0

    # Metadata sniffed passively from \fonttbl and \stylesheet (while skipping their text!)
    mono_fonts: Set[int] = set()
    style_headings: Dict[int, int] = {}
    style_quotes: Set[int] = set()
    cur_fonttbl_fid: Optional[int] = None
    cur_fonttbl_is_mono: bool = False
    cur_fonttbl_name: List[str] = []
    cur_style_id: Optional[int] = None
    cur_style_name: List[str] = []

    paragraphs: List[_RtfParagraph] = []
    cur_para = _RtfParagraph()
    hex_buf = bytearray()
    skip_chars = 0
    pending_high_surrogate: Optional[int] = None

    def flush_hex() -> None:
        nonlocal hex_buf
        if hex_buf:
            if not state.skip:
                decoded = _decode_bytes_with_codepage(bytes(hex_buf), codepage)
                emit_text(decoded)
            hex_buf.clear()

    def flush_surrogate() -> None:
        nonlocal pending_high_surrogate
        if pending_high_surrogate is not None:
            emit_text("\ufffd")
            pending_high_surrogate = None

    def emit_text(chunk: str) -> None:
        if not chunk or state.skip:
            return
        is_code = (state.font_id != default_font) and (state.font_id in mono_fonts)
        cur_para.runs.append((chunk, state.bold, state.italic, is_code))

    def finish_paragraph() -> None:
        nonlocal cur_para
        flush_hex()
        flush_surrogate()
        paragraphs.append(cur_para)
        cur_para = _RtfParagraph()

    def _finalize_fonttbl_entry() -> None:
        nonlocal cur_fonttbl_fid, cur_fonttbl_is_mono, cur_fonttbl_name
        if cur_fonttbl_fid is not None:
            fname = "".join(cur_fonttbl_name).strip().rstrip(";").lower()
            if cur_fonttbl_is_mono or any(
                tok in fname for tok in ("courier", "consolas", "menlo", "monaco", "monospace", "fira code", "jetbrains mono")
            ):
                mono_fonts.add(cur_fonttbl_fid)
        cur_fonttbl_fid = None
        cur_fonttbl_is_mono = False
        cur_fonttbl_name = []

    def _finalize_style_entry() -> None:
        nonlocal cur_style_id, cur_style_name
        if cur_style_id is not None:
            sname = "".join(cur_style_name).strip().rstrip(";").lower()
            m_h = re.match(r"^heading\s*([1-6])$", sname)
            if m_h:
                style_headings[cur_style_id] = int(m_h.group(1))
            elif sname in ("quote", "block quote", "blockquote", "quotation"):
                style_quotes.add(cur_style_id)
        cur_style_id = None
        cur_style_name = []

    while i < n:
        ch = text[i]

        # Handle \ucN replacement character skipping immediately after \uN
        if skip_chars > 0:
            if ch in ("\r", "\n"):
                i += 1
                continue
            if ch in ("{", "}"):
                # Brace boundary stops ANSI fallback skipping
                skip_chars = 0
                # Fall through to process the brace normally
            elif ch == "\\":
                if i + 1 < n and text[i + 1] == "'" and i + 3 < n:
                    # Hex escape \'xx counts as 1 ANSI fallback char
                    i += 4
                    skip_chars -= 1
                    continue
                if i + 1 < n and not text[i + 1].isalpha():
                    # Escaped symbol like \\ \{ \} \~ \_ counts as 1 ANSI fallback char
                    i += 2
                    skip_chars -= 1
                    continue
                # Any other control word stops replacement skipping
                skip_chars = 0
            else:
                i += 1
                skip_chars -= 1
                continue

        if ch == "{":
            flush_hex()
            stack.append(
                _RtfState(
                    uc=state.uc,
                    bold=state.bold,
                    italic=state.italic,
                    skip=state.skip,
                    font_id=state.font_id,
                    in_fonttbl=state.in_fonttbl,
                    in_stylesheet=state.in_stylesheet,
                )
            )
            if state.in_fonttbl:
                cur_fonttbl_fid = None
                cur_fonttbl_is_mono = False
                cur_fonttbl_name = []
            if state.in_stylesheet:
                cur_style_id = None
                cur_style_name = []
            i += 1
            continue

        if ch == "}":
            flush_hex()
            if state.in_fonttbl:
                _finalize_fonttbl_entry()
            if state.in_stylesheet:
                _finalize_style_entry()
            if stack:
                state = stack.pop()
            i += 1
            continue

        if ch in ("\r", "\n"):
            # Unescaped CR/LF are layout whitespace in RTF
            i += 1
            continue

        if ch == "\\":
            if i + 1 >= n:
                break
            nxt = text[i + 1]

            # 1. Hex byte escape: \'hh
            if nxt == "'":
                if i + 3 < n:
                    hex_str = text[i + 2 : i + 4]
                    try:
                        byte_val = int(hex_str, 16)
                        if not state.skip:
                            hex_buf.append(byte_val)
                        i += 4
                        continue
                    except ValueError as exc:
                        log_suppressed(_logger, f"Malformed RTF hex escape \\'{hex_str}", exc)
                i += 2
                continue

            flush_hex()

            # 2. Control symbols (backslash + non-alpha)
            if not nxt.isalpha():
                i += 2
                if nxt == "*":
                    # Ignorable destination group: skip entire current brace group
                    state.skip = True
                elif nxt in ("\\", "{", "}"):
                    emit_text(nxt)
                elif nxt == "~":
                    emit_text("\u00a0")
                elif nxt == "_":
                    emit_text("-")
                elif nxt == "-":
                    # Optional soft hyphen -> omit in Markdown
                    pass
                elif nxt == "\r":
                    if i < n and text[i] == "\n":
                        i += 1
                    if not state.skip:
                        finish_paragraph()
                elif nxt == "\n":
                    if not state.skip:
                        finish_paragraph()
                continue

            # 3. Control word: \word[optional signed int][optional single space delimiter]
            j = i + 1
            while j < n and text[j].isalpha():
                j += 1
            word = text[i + 1 : j]

            # Optional signed integer parameter
            param: Optional[int] = None
            k = j
            if k < n and (text[k] == "-" or text[k].isdigit()):
                k_start = k
                if text[k] == "-":
                    k += 1
                digits_start = k
                while k < n and text[k].isdigit():
                    k += 1
                if k > digits_start:
                    try:
                        param = int(text[k_start:k])
                    except ValueError as exc:
                        log_suppressed(_logger, f"Malformed RTF numeric parameter on \\{word}", exc)
                        param = None
                else:
                    k = j

            # Optional single space delimiter consumed by control word
            if k < n and text[k] == " ":
                k += 1
            i = k

            # Binary data control word \binN must advance past raw bytes even inside skipped groups
            if word == "bin" and param is not None and param > 0:
                i = min(n, i + param)
                continue

            # Sniff fonttbl & stylesheet metadata even while skipping text output
            if state.in_fonttbl:
                if word == "f" and param is not None:
                    cur_fonttbl_fid = param
                elif word == "fmodern":
                    cur_fonttbl_is_mono = True
                continue

            if state.in_stylesheet:
                if word == "s" and param is not None:
                    cur_style_id = param
                continue

            if state.skip:
                continue

            # Destination groups to skip
            if word == "fonttbl":
                state.skip = True
                state.in_fonttbl = True
                continue
            if word == "stylesheet":
                state.skip = True
                state.in_stylesheet = True
                continue
            if word in _RTF_SKIP_DESTINATIONS:
                state.skip = True
                continue

            # Encoding / codepage controls
            if word == "ansicpg" and param is not None:
                codepage = _CODEPAGE_MAP.get(param, f"cp{param}")
                continue
            if word == "mac":
                codepage = "mac_roman"
                continue
            if word == "pc":
                codepage = "cp437"
                continue
            if word == "pca":
                codepage = "cp850"
                continue
            if word == "deff" and param is not None:
                default_font = param
                state.font_id = param
                continue

            # Unicode replacement character count \ucN
            if word == "uc":
                state.uc = max(0, param if param is not None else 1)
                continue

            # Unicode codepoint escape \uN
            if word == "u" and param is not None:
                cp = param + 65536 if param < 0 else param
                if 0xD800 <= cp <= 0xDBFF:
                    flush_surrogate()
                    pending_high_surrogate = cp
                elif 0xDC00 <= cp <= 0xDFFF and pending_high_surrogate is not None:
                    combined = 0x10000 + ((pending_high_surrogate - 0xD800) << 10) + (cp - 0xDC00)
                    pending_high_surrogate = None
                    try:
                        emit_text(chr(combined))
                    except ValueError as exc:
                        log_suppressed(_logger, f"Invalid RTF surrogate pair {combined}", exc)
                else:
                    flush_surrogate()
                    if 0 <= cp <= 0x10FFFF:
                        try:
                            emit_text(chr(cp))
                        except ValueError as exc:
                            log_suppressed(_logger, f"Invalid RTF Unicode codepoint {cp}", exc)
                skip_chars = state.uc
                continue

            flush_surrogate()

            # Paragraph & line breaks
            if word in ("par", "page"):
                finish_paragraph()
                continue
            if word == "line":
                emit_text("\n")
                continue

            # Paragraph formatting & style controls
            if word == "pard":
                cur_para.heading_level = 0
                cur_para.is_quote = False
                continue
            if word == "plain":
                state.bold = False
                state.italic = False
                state.font_id = default_font
                continue
            if word == "s" and param is not None:
                if param in style_headings:
                    cur_para.heading_level = style_headings[param]
                    cur_para.is_quote = False
                elif param in style_quotes:
                    cur_para.is_quote = True
                    cur_para.heading_level = 0
                elif param == 0:
                    cur_para.heading_level = 0
                    cur_para.is_quote = False
                continue

            # Character formatting controls
            if word == "b":
                state.bold = (param is None) or (param != 0)
                continue
            if word == "i":
                state.italic = (param is None) or (param != 0)
                continue
            if word == "f" and param is not None:
                state.font_id = param
                continue

            # Named character escapes (\tab, \emdash, \endash, \lquote, ...)
            if word in _RTF_CHAR_WORDS:
                emit_text(_RTF_CHAR_WORDS[word])
                continue

            # Unknown/layout RTF control word -> silently ignored per RTF spec
            continue

        # Literal text character
        flush_hex()
        flush_surrogate()
        if state.in_fonttbl:
            cur_fonttbl_name.append(ch)
            if ch == ";":
                _finalize_fonttbl_entry()
        elif state.in_stylesheet:
            cur_style_name.append(ch)
            if ch == ";":
                _finalize_style_entry()
        elif not state.skip:
            emit_text(ch)
        i += 1

    flush_hex()
    flush_surrogate()
    if cur_para.runs:
        paragraphs.append(cur_para)

    # Render paragraphs and normalize Markdown block separation
    rendered_blocks: List[Tuple[str, str]] = []
    for para in paragraphs:
        kind, md_line = _render_rtf_paragraph(para)
        if kind != "empty" and md_line:
            rendered_blocks.append((kind, md_line))

    if not rendered_blocks:
        return ""

    out_parts: List[str] = []
    prev_kind: Optional[str] = None
    for kind, content in rendered_blocks:
        if prev_kind is not None:
            # Keep consecutive list items or blockquote lines tightly grouped with single newline
            if kind == prev_kind and kind in ("bullet", "ordered", "quote"):
                out_parts.append("\n")
            else:
                out_parts.append("\n\n")
        out_parts.append(content)
        prev_kind = kind

    return "".join(out_parts).strip()


def _escape_rtf_text(text: str) -> str:
    """Escape plain text into valid RTF 1.x ASCII with signed 16-bit & surrogate-pair `\\uN?` Unicode."""
    out: List[str] = []
    for ch in text:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == "{":
            out.append("\\{")
        elif ch == "}":
            out.append("\\}")
        elif ch == "\t":
            out.append("\\tab ")
        elif ch == "\n":
            out.append("\\line ")
        elif ch == "\r":
            continue
        elif code < 32:
            # Strip non-printable ASCII control chars
            continue
        elif code <= 127:
            out.append(ch)
        elif code <= 0xFFFF:
            signed = code if code <= 32767 else code - 65536
            out.append(f"\\u{signed}?")
        else:
            # Astral Unicode (> U+FFFF) -> UTF-16 surrogate pair
            cp = code - 0x10000
            high = 0xD800 + (cp >> 10)
            low = 0xDC00 + (cp & 0x3FF)
            out.append(f"\\u{high - 65536}?\\u{low - 65536}?")
    return "".join(out)


def _inline_markdown_to_rtf(text: str) -> str:
    """Convert inline Markdown (`**bold**`, `*italic*`, `***both***`, `` `code` ``) to RTF runs."""
    if not text:
        return ""
    out: List[str] = []
    pos = 0
    for m in _INLINE_MD_RE.finditer(text):
        if m.start() > pos:
            out.append(_escape_rtf_text(text[pos : m.start()]))
        if m.group("code") is not None:
            inner = m.group("code")[1:-1]
            out.append("{\\f1 " + _escape_rtf_text(inner) + "}")
        elif m.group("bolditalic") is not None:
            inner = m.group("bi_inner")
            out.append("{\\b\\i " + _escape_rtf_text(inner) + "}")
        elif m.group("bold") is not None:
            inner = m.group("b_star") if m.group("b_star") is not None else m.group("b_under")
            out.append("{\\b " + _inline_markdown_to_rtf(inner) + "}")
        elif m.group("italic") is not None:
            inner = m.group("i_star") if m.group("i_star") is not None else m.group("i_under")
            out.append("{\\i " + _inline_markdown_to_rtf(inner) + "}")
        pos = m.end()
    if pos < len(text):
        out.append(_escape_rtf_text(text[pos:]))
    return "".join(out)


def markdown_to_rtf(md_text: Any) -> str:
    """
    Convert Markdown into Scrivener-compatible RTF 1.x (`{\\rtf1\\ansi\\ansicpg1252\\cocoartf...}`).

    Supports:
      - ATX headings (`#` .. `######`) with stylesheet styles `\\s1`..`\\s6`
      - Bold (`**...**` / `__...__`), italic (`*...*` / `_..._`), bold+italic (`***...***`)
      - Inline code (`` `...` ``) and fenced code blocks (```` ``` ````) via `\\f1` monospace
      - Blockquotes (`> ...`) via `\\s7` Quote style
      - Bullet lists (`- `, `* `, `+ `) and ordered lists (`1. `)
      - Arbitrary Unicode codepoints (`\\uN?` including negative signed 16-bit & surrogate pairs)
    """
    header = (
        "{\\rtf1\\ansi\\ansicpg1252\\cocoartf2709\\cocoatextscaling0\\cocoaplatform0\n"
        "{\\fonttbl{\\f0\\froman\\fcharset0 Georgia;}{\\f1\\fmodern\\fcharset0 Courier New;}}\n"
        "{\\colortbl;\\red255\\green255\\blue255;\\red30\\green41\\blue59;}\n"
        "{\\*\\expandedcolortbl;;\\cssrgb\\c15686\\c20784\\c29020;}\n"
        "{\\stylesheet{\\s0 Normal;}"
        "{\\s1\\b\\fs36 Heading 1;}{\\s2\\b\\fs32 Heading 2;}"
        "{\\s3\\b\\fs28 Heading 3;}{\\s4\\b\\fs26 Heading 4;}"
        "{\\s5\\b\\fs24 Heading 5;}{\\s6\\b\\fs22 Heading 6;}"
        "{\\s7\\li720 Quote;}}\n"
        "\\deff0\\deflang1033\\uc1\n"
    )
    if not md_text:
        return header + "\\pard\\s0\\fs24\\par\n}"

    normalized = str(md_text).replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    heading_sizes = {1: 36, 2: 32, 3: 28, 4: 26, 5: 24, 6: 22}

    body_chunks: List[str] = []
    para_lines: List[str] = []
    in_fence = False
    fence_lines: List[str] = []

    def flush_para() -> None:
        nonlocal para_lines
        if not para_lines:
            return
        joined = "\\line ".join(_inline_markdown_to_rtf(ln) for ln in para_lines)
        body_chunks.append(f"\\pard\\s0\\sa160\\f0\\fs24 {joined}\\par\n")
        para_lines = []

    def flush_fence() -> None:
        nonlocal fence_lines
        if fence_lines:
            escaped_code = "\\line ".join(_escape_rtf_text(ln) for ln in fence_lines)
            body_chunks.append(f"\\pard\\s0\\li360\\sa160\\f1\\fs20 {escaped_code}\\f0\\fs24\\par\n")
        fence_lines = []

    for line in lines:
        if _FENCE_RE.match(line.strip()):
            flush_para()
            if in_fence:
                flush_fence()
                in_fence = False
            else:
                in_fence = True
            continue

        if in_fence:
            fence_lines.append(line)
            continue

        if not line.strip():
            flush_para()
            continue

        m_head = _HEADING_RE.match(line)
        if m_head:
            flush_para()
            level = len(m_head.group(1))
            fs = heading_sizes.get(level, 24)
            content_rtf = _inline_markdown_to_rtf(m_head.group(2))
            body_chunks.append(
                f"\\pard\\s{level}\\sb240\\sa120\\b\\f0\\fs{fs} {content_rtf}\\b0\\fs24\\par\n"
            )
            continue

        m_quote = _BLOCKQUOTE_RE.match(line)
        if m_quote:
            flush_para()
            content_rtf = _inline_markdown_to_rtf(m_quote.group(1))
            body_chunks.append(f"\\pard\\s7\\li720\\ri360\\sa120\\f0\\fs24 {content_rtf}\\par\n")
            continue

        m_bullet = _BULLET_RE.match(line)
        if m_bullet:
            flush_para()
            depth = len(m_bullet.group(1).expandtabs(2)) // 2
            li = 360 * (depth + 1)
            content_rtf = _inline_markdown_to_rtf(m_bullet.group(2))
            body_chunks.append(f"\\pard\\s0\\li{li}\\fi-180\\f0\\fs24\\bullet\\tab {content_rtf}\\par\n")
            continue

        m_ord = _ORDERED_RE.match(line)
        if m_ord:
            flush_para()
            depth = len(m_ord.group(1).expandtabs(2)) // 2
            li = 360 * (depth + 1)
            num = m_ord.group(2)
            content_rtf = _inline_markdown_to_rtf(m_ord.group(3))
            body_chunks.append(f"\\pard\\s0\\li{li}\\fi-180\\f0\\fs24 {num}.\\tab {content_rtf}\\par\n")
            continue

        para_lines.append(line)

    if in_fence:
        flush_fence()
    flush_para()

    if not body_chunks:
        body_chunks.append("\\pard\\s0\\fs24\\par\n")

    return header + "".join(body_chunks) + "}"


# ----------------------------------------------------------------------
# 2. Scrivener 2 / 3 Bundle Importer (`ScrivenerImporter`)
# ----------------------------------------------------------------------

@dataclass
class _ParsedScrivNode:
    scriv_type: str
    mw_type: str
    title: str
    uuid_val: str = ""
    id_val: str = ""
    synopsis: str = ""
    notes: str = ""
    content_md: str = ""
    label: str = "None"
    status: str = "To Do"
    target_words: int = 0
    children: List["_ParsedScrivNode"] = field(default_factory=list)


class ScrivenerImporter:
    """
    Native Scrivener 2 and Scrivener 3 `.scriv` bundle importer.

    Supports:
      - Scrivener 3 (`Files/Data/<UUID>/content.rtf`, `synopsis.txt`, `notes.rtf`)
      - Scrivener 2 (`Files/Docs/<ID>.rtf`, `<ID>_synopsis.txt`, `<ID>_notes.rtf`)
      - Recursive `<Binder>` trees (`DraftFolder`/`Manuscript`, `ResearchFolder`,
        `TrashFolder`, `Folder`, `Text`), `<LabelSettings>`, `<StatusSettings>`,
        synopses, notes, and word targets.
      - Strict `os.path.realpath` containment guards on every UUID/ID lookup.
    """

    @staticmethod
    def _locate_scrivx(scriv_path: str) -> Tuple[str, str]:
        """Locate `(scriv_root_dir, scrivx_file_path)` safely with containment checks."""
        if not scriv_path:
            raise FileNotFoundError("Scrivener bundle path cannot be empty.")

        abs_input = os.path.abspath(scriv_path)
        if os.path.isfile(abs_input) and abs_input.lower().endswith(".scrivx"):
            scriv_root = os.path.dirname(abs_input)
            scrivx_path = _assert_contained_path(
                scriv_root, os.path.basename(abs_input), context=".scrivx manifest"
            )
            return scriv_root, scrivx_path

        if not os.path.isdir(abs_input):
            raise FileNotFoundError(f"Scrivener bundle directory not found: {scriv_path}")

        candidates = [
            fname
            for fname in sorted(os.listdir(abs_input))
            if fname.lower().endswith(".scrivx") and not fname.startswith(".")
        ]
        if not candidates:
            raise FileNotFoundError(f"No .scrivx manifest found inside '{abs_input}'.")

        # Prefer manifest matching the `.scriv` folder stem when multiple exist
        folder_stem = os.path.basename(abs_input)
        if folder_stem.lower().endswith(".scriv"):
            folder_stem = folder_stem[:-6]
        chosen = candidates[0]
        for cand in candidates:
            if cand[:-7].lower() == folder_stem.lower():
                chosen = cand
                break

        scrivx_path = _assert_contained_path(abs_input, chosen, context=".scrivx manifest")
        if not os.path.isfile(scrivx_path):
            raise FileNotFoundError(f"Scrivener manifest is not a readable file: {scrivx_path}")
        return abs_input, scrivx_path

    @staticmethod
    def _parse_label_map(root: _stdlib_ET.Element) -> Dict[str, str]:
        labels: Dict[str, str] = {}
        settings = root.find("LabelSettings")
        if settings is None:
            return labels
        for el in settings.findall(".//Label"):
            lid = (el.attrib.get("ID") or "").strip()
            name = (el.text or el.attrib.get("Name") or "").strip()
            if lid and name:
                labels[lid] = "None" if lid == "-1" or name.lower() in ("no label", "none") else name
        return labels

    @staticmethod
    def _parse_status_map(root: _stdlib_ET.Element) -> Dict[str, str]:
        statuses: Dict[str, str] = {}
        settings = root.find("StatusSettings")
        if settings is None:
            return statuses
        for el in settings.findall(".//Status"):
            sid = (el.attrib.get("ID") or "").strip()
            name = (el.text or el.attrib.get("Name") or "").strip()
            if sid and name:
                statuses[sid] = "To Do" if sid == "-1" or name.lower() in ("no status", "none") else name
        return statuses

    @staticmethod
    def _detect_format_version(root: _stdlib_ET.Element, scriv_root: str) -> str:
        """Detect whether the bundle uses Scrivener 3 (`Files/Data/<UUID>`) or Scrivener 2 (`Files/Docs/<ID>`)."""
        has_data_dir = os.path.isdir(os.path.join(scriv_root, "Files", "Data"))
        has_docs_dir = os.path.isdir(os.path.join(scriv_root, "Files", "Docs"))
        binder_items = root.findall(".//BinderItem")
        has_uuid = any(bool((el.attrib.get("UUID") or "").strip()) for el in binder_items)
        has_num_id = any(bool((el.attrib.get("ID") or "").strip()) for el in binder_items)
        xml_ver = (root.attrib.get("Version") or "").strip()

        if has_docs_dir and not has_data_dir and has_num_id:
            return "Scrivener 2"
        if has_uuid or (has_data_dir and not has_docs_dir):
            return "Scrivener 3"
        if has_docs_dir or has_num_id or xml_ver.startswith("1."):
            return "Scrivener 2"
        return "Scrivener 3"

    @staticmethod
    def _read_contained_file(scriv_root: str, *rel_parts: str, context: str) -> Optional[str]:
        """Resolve and read a text/RTF file strictly contained within `scriv_root`, or None if absent."""
        resolved = _assert_contained_path(scriv_root, *rel_parts, context=context)
        if not os.path.isfile(resolved):
            return None
        try:
            with open(resolved, "r", encoding="utf-8", errors="replace") as fh:
                return fh.read()
        except OSError as exc:
            log_suppressed(_logger, f"Failed reading Scrivener file {resolved}", exc)
            return None

    @classmethod
    def _load_item_files(
        cls,
        scriv_root: str,
        uuid_val: str,
        id_val: str,
        scriv_type: str,
        warnings: List[str],
    ) -> Tuple[str, str, str]:
        """
        Load `(content_md, synopsis_text, notes_md)` for a binder item from either
        Scrivener 3 (`Files/Data/<UUID>/...`) or Scrivener 2 (`Files/Docs/<ID>...`)
        under strict `os.path.realpath` containment.
        """
        content_md = ""
        synopsis_text = ""
        notes_md = ""

        # Validate BOTH identifiers up-front (even if files do not exist!)
        safe_uuid = _validate_scriv_identifier(uuid_val, attr_name="UUID") if uuid_val else ""
        safe_id = _validate_scriv_identifier(id_val, attr_name="ID") if id_val else ""

        if safe_uuid:
            # Verify the UUID directory itself stays strictly inside Files/Data
            _assert_contained_path(
                scriv_root, "Files", "Data", safe_uuid, context=f"Scrivener 3 UUID '{safe_uuid}'"
            )

            raw_content = cls._read_contained_file(
                scriv_root, "Files", "Data", safe_uuid, "content.rtf",
                context=f"Scrivener 3 content.rtf ({safe_uuid})",
            )
            if raw_content is not None:
                content_md = rtf_to_markdown(raw_content)
            else:
                raw_txt = cls._read_contained_file(
                    scriv_root, "Files", "Data", safe_uuid, "content.txt",
                    context=f"Scrivener 3 content.txt ({safe_uuid})",
                )
                if raw_txt is not None:
                    content_md = raw_txt.replace("\r\n", "\n").replace("\r", "\n").strip()

            raw_syn = cls._read_contained_file(
                scriv_root, "Files", "Data", safe_uuid, "synopsis.txt",
                context=f"Scrivener 3 synopsis.txt ({safe_uuid})",
            )
            if raw_syn is not None:
                synopsis_text = raw_syn.replace("\r\n", "\n").replace("\r", "\n").strip()

            raw_notes = cls._read_contained_file(
                scriv_root, "Files", "Data", safe_uuid, "notes.rtf",
                context=f"Scrivener 3 notes.rtf ({safe_uuid})",
            )
            if raw_notes is not None:
                notes_md = rtf_to_markdown(raw_notes)
            else:
                raw_notes_txt = cls._read_contained_file(
                    scriv_root, "Files", "Data", safe_uuid, "notes.txt",
                    context=f"Scrivener 3 notes.txt ({safe_uuid})",
                )
                if raw_notes_txt is not None:
                    notes_md = raw_notes_txt.replace("\r\n", "\n").replace("\r", "\n").strip()

        if safe_id:
            # Scrivener 2 layout: Files/Docs/<ID>.rtf, <ID>_synopsis.txt, <ID>_notes.rtf
            _assert_contained_path(
                scriv_root, "Files", "Docs", f"{safe_id}.rtf", context=f"Scrivener 2 ID '{safe_id}'"
            )
            if not content_md:
                raw_content = cls._read_contained_file(
                    scriv_root, "Files", "Docs", f"{safe_id}.rtf",
                    context=f"Scrivener 2 {safe_id}.rtf",
                )
                if raw_content is not None:
                    content_md = rtf_to_markdown(raw_content)
                else:
                    raw_txt = cls._read_contained_file(
                        scriv_root, "Files", "Docs", f"{safe_id}.txt",
                        context=f"Scrivener 2 {safe_id}.txt",
                    )
                    if raw_txt is not None:
                        content_md = raw_txt.replace("\r\n", "\n").replace("\r", "\n").strip()

            if not synopsis_text:
                raw_syn = cls._read_contained_file(
                    scriv_root, "Files", "Docs", f"{safe_id}_synopsis.txt",
                    context=f"Scrivener 2 {safe_id}_synopsis.txt",
                )
                if raw_syn is not None:
                    synopsis_text = raw_syn.replace("\r\n", "\n").replace("\r", "\n").strip()

            if not notes_md:
                raw_notes = cls._read_contained_file(
                    scriv_root, "Files", "Docs", f"{safe_id}_notes.rtf",
                    context=f"Scrivener 2 {safe_id}_notes.rtf",
                )
                if raw_notes is not None:
                    notes_md = rtf_to_markdown(raw_notes)
                else:
                    raw_notes_txt = cls._read_contained_file(
                        scriv_root, "Files", "Docs", f"{safe_id}_notes.txt",
                        context=f"Scrivener 2 {safe_id}_notes.txt",
                    )
                    if raw_notes_txt is not None:
                        notes_md = raw_notes_txt.replace("\r\n", "\n").replace("\r", "\n").strip()

        if scriv_type in ("PDF", "Image", "WebArchive", "Movie", "Sound"):
            warnings.append(f"Skipped unsupported binary Scrivener attachment type '{scriv_type}'.")

        return content_md, synopsis_text, notes_md

    @staticmethod
    def _extract_target_words(item_el: _stdlib_ET.Element) -> int:
        """Extract word target from Scrivener 3 `<TextSettings><Target>` or Scrivener 2 `<MetaData><Target>`."""
        for xpath in ("TextSettings/Target", "MetaData/Target", "Target"):
            target_el = item_el.find(xpath)
            if target_el is not None and (target_el.text or "").strip():
                t_type = (target_el.attrib.get("Type") or target_el.attrib.get("CountType") or "Words").strip().lower()
                if t_type in ("", "words", "word"):
                    val = _safe_int(target_el.text, 0)
                    if val > 0:
                        return val
        return 0

    @staticmethod
    def _extract_custom_mw_type(item_el: _stdlib_ET.Element) -> Optional[str]:
        """Read optional Multi-Writer item subtype preserved inside `<MetaData><CustomMetaData>`."""
        for md_item in item_el.findall("./MetaData/CustomMetaData/MetaDataItem"):
            fid = (md_item.findtext("FieldID") or "").strip().lower()
            val = (md_item.findtext("Value") or "").strip().lower()
            if fid == "mw_type" and val in ("character", "location", "research", "text", "folder", "trash"):
                return val
        return None

    @classmethod
    def _parse_binder_item(
        cls,
        item_el: _stdlib_ET.Element,
        scriv_root: str,
        label_map: Dict[str, str],
        status_map: Dict[str, str],
        warnings: List[str],
        depth: int = 0,
    ) -> _ParsedScrivNode:
        if depth > _MAX_BINDER_DEPTH:
            raise ValueError(f"Scrivener binder nesting exceeds maximum supported depth ({_MAX_BINDER_DEPTH}).")

        scriv_type = (item_el.attrib.get("Type") or "Text").strip()
        uuid_val = (item_el.attrib.get("UUID") or "").strip()
        id_val = (item_el.attrib.get("ID") or "").strip()
        title = (item_el.findtext("Title") or "Untitled").strip() or "Untitled"

        children_el = item_el.find("Children")
        has_children = children_el is not None and len(children_el.findall("BinderItem")) > 0

        # Map Scrivener BinderItem Type -> Multi-Writer BinderItem.type
        custom_type = cls._extract_custom_mw_type(item_el)
        if custom_type:
            mw_type = custom_type
        elif scriv_type == "TrashFolder":
            mw_type = "trash"
        elif scriv_type in ("DraftFolder", "ResearchFolder", "Folder", "RootFolder"):
            mw_type = "folder"
        elif scriv_type == "Text":
            mw_type = "text"
        else:
            mw_type = "folder" if has_children else "research"

        # Strict containment validation + file content load
        content_md, synopsis_text, notes_md = cls._load_item_files(
            scriv_root=scriv_root,
            uuid_val=uuid_val,
            id_val=id_val,
            scriv_type=scriv_type,
            warnings=warnings,
        )

        # Fallback to inline XML <Synopsis> / <Notes> if sidecar files were absent
        if not synopsis_text:
            inline_syn = (item_el.findtext("Synopsis") or item_el.findtext("MetaData/Synopsis") or "").strip()
            if inline_syn:
                synopsis_text = inline_syn
        if not notes_md:
            inline_notes = (item_el.findtext("Notes") or item_el.findtext("MetaData/Notes") or "").strip()
            if inline_notes:
                notes_md = rtf_to_markdown(inline_notes)

        # Label & Status lookup
        meta_el = item_el.find("MetaData")
        label = "None"
        status = "To Do"
        if meta_el is not None:
            lid = (meta_el.findtext("LabelID") or "").strip()
            if lid and lid in label_map:
                label = label_map[lid]
            else:
                direct_label = (meta_el.findtext("Label") or "").strip()
                if direct_label:
                    label = direct_label

            sid = (meta_el.findtext("StatusID") or "").strip()
            if sid and sid in status_map:
                status = status_map[sid]
            else:
                direct_status = (meta_el.findtext("Status") or "").strip()
                if direct_status:
                    status = direct_status

        target_words = cls._extract_target_words(item_el)

        node = _ParsedScrivNode(
            scriv_type=scriv_type,
            mw_type=mw_type,
            title=title,
            uuid_val=uuid_val,
            id_val=id_val,
            synopsis=synopsis_text,
            notes=notes_md,
            content_md=content_md,
            label=label,
            status=status,
            target_words=target_words,
        )

        if children_el is not None:
            for child_el in children_el.findall("BinderItem"):
                node.children.append(
                    cls._parse_binder_item(
                        child_el,
                        scriv_root=scriv_root,
                        label_map=label_map,
                        status_map=status_map,
                        warnings=warnings,
                        depth=depth + 1,
                    )
                )

        return node

    @classmethod
    def import_scriv(cls, scriv_dir: str, project: Any) -> Dict[str, Any]:
        """
        Import a Scrivener 2 or Scrivener 3 `.scriv` bundle into `project`.

        Performs full pre-flight XML security & `os.path.realpath` containment
        validation across the entire binder tree BEFORE mutating `project`.

        Returns:
            `{imported_items, folders, scenes, format_version, title, warnings}`
        """
        scriv_root, scrivx_path = cls._locate_scrivx(scriv_dir)
        with open(scrivx_path, "r", encoding="utf-8", errors="replace") as fh:
            raw_xml = fh.read()

        root = _parse_xml_safe(raw_xml)
        if root.tag != "ScrivenerProject":
            raise ValueError(f"Expected <ScrivenerProject> root element in '{scrivx_path}', got <{root.tag}>.")

        format_version = cls._detect_format_version(root, scriv_root)
        label_map = cls._parse_label_map(root)
        status_map = cls._parse_status_map(root)

        # Resolve project title (prefer explicit <ProjectProperties><ProjectTitle>, fallback to .scrivx stem)
        explicit_title = (
            (root.findtext("ProjectProperties/ProjectTitle") or "").strip()
            or (root.attrib.get("Title") or "").strip()
        )
        scrivx_stem = os.path.splitext(os.path.basename(scrivx_path))[0]
        resolved_title = explicit_title or scrivx_stem or "Imported Scrivener Project"

        explicit_author = (root.findtext("ProjectProperties/Author") or "").strip()

        binder_el = root.find("Binder")
        if binder_el is None:
            raise ValueError(f"Missing <Binder> section in Scrivener manifest '{scrivx_path}'.")

        warnings: List[str] = []

        # Phase 1: Pre-flight parse & containment verification over entire tree BEFORE touching `project`
        parsed_roots: List[_ParsedScrivNode] = []
        for child_el in binder_el.findall("BinderItem"):
            parsed_roots.append(
                cls._parse_binder_item(
                    child_el,
                    scriv_root=scriv_root,
                    label_map=label_map,
                    status_map=status_map,
                    warnings=warnings,
                    depth=0,
                )
            )

        # Phase 2: Populate MultiWriterProject cleanly
        if hasattr(project, "title") and (
            not project.title
            or project.title in ("Untitled Project", "New Manuscript", "Imported Scrivener Project")
        ):
            project.title = resolved_title
        if explicit_author and hasattr(project, "author") and (not project.author or project.author == "Author"):
            project.author = explicit_author

        counts = {"folders": 0, "scenes": 0}
        existing_trash_id = (
            project.get_trash_folder_id()
            if hasattr(project, "get_trash_folder_id") and getattr(project, "items", None)
            else None
        )

        def _insert_node(node: _ParsedScrivNode, parent_id: Optional[str]) -> None:
            # Reuse existing project Trash folder when importing into a non-empty project
            if node.mw_type == "trash" and parent_id is None and existing_trash_id is not None:
                target_id = existing_trash_id
                existing_trash = project.items.get(target_id)
                if existing_trash is not None:
                    if node.synopsis and not existing_trash.synopsis:
                        existing_trash.synopsis = node.synopsis
                    if node.notes and not existing_trash.notes:
                        existing_trash.notes = node.notes
                for child in node.children:
                    _insert_node(child, target_id)
                return

            item = project.add_item(
                node.title,
                item_type=node.mw_type,
                parent_id=parent_id,
                synopsis=node.synopsis,
                target_words=node.target_words,
            )
            item.notes = node.notes
            item.label = node.label or "None"
            item.status = node.status or "To Do"

            if node.mw_type in ("folder", "trash"):
                counts["folders"] += 1
                if node.content_md:
                    project.save_text(item.id, node.content_md)
            else:
                counts["scenes"] += 1
                # Overwrite add_item's default `# Title\n\n` stub with exact imported prose
                project.save_text(item.id, node.content_md)

            for child in node.children:
                _insert_node(child, item.id)

        for root_node in parsed_roots:
            _insert_node(root_node, None)

        if hasattr(project, "mark_dirty"):
            project.mark_dirty()
        project.save(force=True)

        return {
            "imported_items": counts["folders"] + counts["scenes"],
            "folders": counts["folders"],
            "scenes": counts["scenes"],
            "format_version": format_version,
            "title": resolved_title,
            "warnings": warnings,
        }


# ----------------------------------------------------------------------
# 3. Scrivener 3 Bundle Exporter (`ScrivenerExporter`)
# ----------------------------------------------------------------------

class ScrivenerExporter:
    """
    Standards-compliant Scrivener 3 `.scriv` bundle exporter.

    Generates:
      - `<safe_title>.scrivx` XML manifest (`Version="2.0"`, `<Binder>`,
        `<LabelSettings>`, `<StatusSettings>`, `<ProjectProperties>`)
      - `Files/Data/<UUID>/content.rtf` (for text items and non-empty folders)
      - `Files/Data/<UUID>/synopsis.txt` (when non-empty)
      - `Files/Data/<UUID>/notes.rtf` (when non-empty)
      - `Settings/ui-common.xml`

    Every file is persisted atomically via `atomic_write`, and `project` is
    accessed strictly read-only.
    """

    @staticmethod
    def _format_scriv_timestamp(ts: Optional[float] = None) -> str:
        t = time.gmtime(ts if ts is not None else time.time())
        return time.strftime("%Y-%m-%d %H:%M:%S +0000", t)

    @staticmethod
    def _safe_bundle_stem(title: str) -> str:
        raw = re.sub(r"[^A-Za-z0-9_\-]+", "_", (title or "").strip()).strip("_")
        return PathSecurity.sanitize_filename(raw or "Manuscript")

    @staticmethod
    def _allocate_item_uuid(item_id: str, used: Set[str]) -> str:
        cand = str(item_id or "").strip().upper()
        if _UUID_RE.fullmatch(cand) and cand not in used:
            used.add(cand)
            return cand
        fresh = str(uuid.uuid4()).upper()
        while fresh in used:
            fresh = str(uuid.uuid4()).upper()
        used.add(fresh)
        return fresh

    @staticmethod
    def _classify_root_scriv_type(
        item: Any,
        draft_assigned: bool,
        research_assigned: bool,
    ) -> str:
        mw_type = getattr(item, "type", "text")
        title_l = str(getattr(item, "title", "") or "").strip().lower()
        if mw_type == "trash":
            return "TrashFolder"
        if mw_type == "folder":
            if not research_assigned and "research" in title_l:
                return "ResearchFolder"
            if not draft_assigned and (
                title_l in ("manuscript", "draft", "paper draft", "book", "novel", "thesis")
                or "manuscript" in title_l
                or "draft" in title_l
            ):
                return "DraftFolder"
            return "Folder"
        return "Text"

    @staticmethod
    def _indent_xml(elem: _stdlib_ET.Element, level: int = 0) -> None:
        """Pretty-print ElementTree XML in-place (compatible across Python 3.8+)."""
        indent = "\n" + "  " * level
        if len(elem):
            if not elem.text or not elem.text.strip():
                elem.text = indent + "  "
            for child in elem:
                ScrivenerExporter._indent_xml(child, level + 1)
                if not child.tail or not child.tail.strip():
                    child.tail = indent + "  "
            if not elem[-1].tail or not elem[-1].tail.strip():
                elem[-1].tail = indent
        elif level and (not elem.tail or not elem.tail.strip()):
            elem.tail = indent

    @classmethod
    def export_scriv(cls, project: Any, output_scriv_dir: str) -> Dict[str, Any]:
        """
        Export a `MultiWriterProject` into a standards-compliant Scrivener 3 `.scriv` directory.

        Returns:
            `{output_dir, scrivx_path, exported_items, folders, scenes, format_version, title, warnings}`
        """
        if project is None:
            raise ValueError("Cannot export None project to Scrivener format.")
        if not output_scriv_dir:
            raise ValueError("Output .scriv directory path cannot be empty.")

        abs_out = os.path.abspath(output_scriv_dir)
        files_data_dir = os.path.join(abs_out, "Files", "Data")
        settings_dir = os.path.join(abs_out, "Settings")
        os.makedirs(files_data_dir, exist_ok=True)
        os.makedirs(settings_dir, exist_ok=True)

        proj_title = _sanitize_xml_text(getattr(project, "title", "") or "Manuscript").strip() or "Manuscript"
        proj_author = _sanitize_xml_text(getattr(project, "author", "") or "").strip()
        safe_stem = cls._safe_bundle_stem(proj_title)
        scrivx_path = _assert_contained_path(abs_out, f"{safe_stem}.scrivx", context="export .scrivx")

        items_map: Dict[str, Any] = getattr(project, "items", None) or {}
        root_ids: List[str] = list(getattr(project, "root_item_ids", None) or [])
        if not root_ids and items_map:
            root_ids = [iid for iid, it in items_map.items() if not getattr(it, "parent_id", None)]

        # Build Label & Status lookup tables covering defaults + all custom values in project
        label_list: List[str] = []
        for default_lbl in _DEFAULT_LABEL_COLORS:
            label_list.append(default_lbl)
        for it in items_map.values():
            lbl = _sanitize_xml_text(getattr(it, "label", "") or "").strip()
            if lbl and lbl.lower() not in ("none", "no label") and lbl not in label_list:
                label_list.append(lbl)
        label_to_id: Dict[str, str] = {lbl: str(idx + 1) for idx, lbl in enumerate(label_list)}

        status_list: List[str] = list(_DEFAULT_STATUS_ORDER)
        for it in items_map.values():
            st = _sanitize_xml_text(getattr(it, "status", "") or "").strip()
            if st and st.lower() not in ("none", "no status") and st not in status_list:
                status_list.append(st)
        status_to_id: Dict[str, str] = {st: str(idx + 1) for idx, st in enumerate(status_list)}

        now_str = cls._format_scriv_timestamp()
        proj_uuid = str(uuid.uuid4()).upper()
        root_el = _stdlib_ET.Element(
            "ScrivenerProject",
            {
                "Identifier": proj_uuid,
                "Version": "2.0",
                "Creator": "Multi-Writer-Scrivener3-Exporter",
                "Device": "Multi-Writer",
                "Modified": now_str,
                "ModID": str(uuid.uuid4()).upper(),
            },
        )

        # Preserve un-slugified project title & author for exact round-trip
        props_el = _stdlib_ET.SubElement(root_el, "ProjectProperties")
        _stdlib_ET.SubElement(props_el, "ProjectTitle").text = proj_title
        if proj_author:
            _stdlib_ET.SubElement(props_el, "Author").text = proj_author

        binder_el = _stdlib_ET.SubElement(root_el, "Binder")

        used_uuids: Set[str] = set()
        visited_ids: Set[str] = set()
        warnings: List[str] = []
        counts = {"folders": 0, "scenes": 0}
        first_scene_uuid: Optional[str] = None
        draft_assigned = False
        research_assigned = False

        def _export_item(item_id: str, parent_xml: _stdlib_ET.Element, is_root: bool) -> None:
            nonlocal first_scene_uuid, draft_assigned, research_assigned
            if item_id in visited_ids or item_id not in items_map:
                return
            visited_ids.add(item_id)
            item = items_map[item_id]

            mw_type = getattr(item, "type", "text")
            if is_root:
                scriv_type = cls._classify_root_scriv_type(item, draft_assigned, research_assigned)
                if scriv_type == "DraftFolder":
                    draft_assigned = True
                elif scriv_type == "ResearchFolder":
                    research_assigned = True
            else:
                scriv_type = "Folder" if mw_type == "folder" else ("TrashFolder" if mw_type == "trash" else "Text")

            item_uuid = cls._allocate_item_uuid(item_id, used_uuids)
            created_str = cls._format_scriv_timestamp(getattr(item, "created_at", None))
            updated_str = cls._format_scriv_timestamp(getattr(item, "updated_at", None))

            bi_el = _stdlib_ET.SubElement(
                parent_xml,
                "BinderItem",
                {
                    "UUID": item_uuid,
                    "Type": scriv_type,
                    "Created": created_str,
                    "Modified": updated_str,
                },
            )
            _stdlib_ET.SubElement(bi_el, "Title").text = _sanitize_xml_text(
                getattr(item, "title", "Untitled") or "Untitled"
            )

            meta_el = _stdlib_ET.SubElement(bi_el, "MetaData")
            lbl = _sanitize_xml_text(getattr(item, "label", "") or "").strip()
            if lbl and lbl in label_to_id:
                _stdlib_ET.SubElement(meta_el, "LabelID").text = label_to_id[lbl]
            st = _sanitize_xml_text(getattr(item, "status", "") or "").strip()
            if st and st in status_to_id:
                _stdlib_ET.SubElement(meta_el, "StatusID").text = status_to_id[st]
            _stdlib_ET.SubElement(meta_el, "IncludeInCompile").text = (
                "No" if getattr(item, "is_unused", False) or mw_type == "trash" else "Yes"
            )

            # Preserve specialized Multi-Writer subtypes (character, location, research) losslessly
            if mw_type in ("character", "location", "research"):
                cmd_el = _stdlib_ET.SubElement(meta_el, "CustomMetaData")
                mdi_el = _stdlib_ET.SubElement(cmd_el, "MetaDataItem")
                _stdlib_ET.SubElement(mdi_el, "FieldID").text = "mw_type"
                _stdlib_ET.SubElement(mdi_el, "Value").text = mw_type

            target_words = _safe_int(getattr(item, "target_words", 0), 0)
            if target_words > 0:
                ts_el = _stdlib_ET.SubElement(bi_el, "TextSettings")
                tgt_el = _stdlib_ET.SubElement(ts_el, "Target", {"Type": "Words"})
                tgt_el.text = str(target_words)

            # Persist item payload files atomically under Files/Data/<UUID>/
            item_dir = _assert_contained_path(
                abs_out, "Files", "Data", item_uuid, context=f"export UUID '{item_uuid}'"
            )
            prose = _read_project_text_readonly(project, item_id)
            synopsis = str(getattr(item, "synopsis", "") or "")
            notes = str(getattr(item, "notes", "") or "")

            if mw_type in ("folder", "trash"):
                counts["folders"] += 1
                if prose.strip() or synopsis.strip() or notes.strip():
                    os.makedirs(item_dir, exist_ok=True)
                if prose.strip():
                    atomic_write(os.path.join(item_dir, "content.rtf"), markdown_to_rtf(prose))
            else:
                counts["scenes"] += 1
                if first_scene_uuid is None:
                    first_scene_uuid = item_uuid
                os.makedirs(item_dir, exist_ok=True)
                atomic_write(os.path.join(item_dir, "content.rtf"), markdown_to_rtf(prose))

            if synopsis.strip():
                os.makedirs(item_dir, exist_ok=True)
                atomic_write(os.path.join(item_dir, "synopsis.txt"), synopsis)
            if notes.strip():
                os.makedirs(item_dir, exist_ok=True)
                atomic_write(os.path.join(item_dir, "notes.rtf"), markdown_to_rtf(notes))

            child_ids = [cid for cid in (getattr(item, "children", None) or []) if cid in items_map]
            if child_ids:
                children_el = _stdlib_ET.SubElement(bi_el, "Children")
                for cid in child_ids:
                    _export_item(cid, children_el, is_root=False)

        for rid in root_ids:
            _export_item(rid, binder_el, is_root=True)

        # LabelSettings
        ls_el = _stdlib_ET.SubElement(root_el, "LabelSettings")
        _stdlib_ET.SubElement(ls_el, "Title").text = "Label"
        _stdlib_ET.SubElement(ls_el, "DefaultLabelID").text = "-1"
        labels_el = _stdlib_ET.SubElement(ls_el, "Labels")
        _stdlib_ET.SubElement(labels_el, "Label", {"ID": "-1"}).text = "No Label"
        for lbl, lid in label_to_id.items():
            color = _DEFAULT_LABEL_COLORS.get(lbl, "0.50 0.55 0.65")
            _stdlib_ET.SubElement(labels_el, "Label", {"ID": lid, "Color": color}).text = lbl

        # StatusSettings
        ss_el = _stdlib_ET.SubElement(root_el, "StatusSettings")
        _stdlib_ET.SubElement(ss_el, "Title").text = "Status"
        _stdlib_ET.SubElement(ss_el, "DefaultStatusID").text = "-1"
        statuses_el = _stdlib_ET.SubElement(ss_el, "StatusItems")
        _stdlib_ET.SubElement(statuses_el, "Status", {"ID": "-1"}).text = "No Status"
        for st, sid in status_to_id.items():
            _stdlib_ET.SubElement(statuses_el, "Status", {"ID": sid}).text = st

        cls._indent_xml(root_el)
        xml_bytes = _stdlib_ET.tostring(root_el, encoding="utf-8", xml_declaration=True)
        atomic_write(scrivx_path, xml_bytes.decode("utf-8"))

        # Write Scrivener 3 Settings/ui-common.xml atomically
        ui_root = _stdlib_ET.Element("UIStates")
        binder_ui = _stdlib_ET.SubElement(ui_root, "Binder", {"Show": "Yes"})
        _stdlib_ET.SubElement(binder_ui, "ShowCollections").text = "No"
        editors_ui = _stdlib_ET.SubElement(ui_root, "Editors", {"Primary": "Editor1"})
        ed1 = _stdlib_ET.SubElement(editors_ui, "Editor1")
        _stdlib_ET.SubElement(ed1, "ViewMode").text = "Single"
        if first_scene_uuid:
            hist = _stdlib_ET.SubElement(ed1, "History", {"CurrentIndex": "0"})
            _stdlib_ET.SubElement(hist, "HistoryItem", {"Type": "BinderItems", "ViewMode": "Single"}).text = first_scene_uuid
        cls._indent_xml(ui_root)
        ui_xml = _stdlib_ET.tostring(ui_root, encoding="utf-8", xml_declaration=True).decode("utf-8")
        ui_common_path = _assert_contained_path(
            abs_out, "Settings", "ui-common.xml", context="export Settings/ui-common.xml"
        )
        atomic_write(ui_common_path, ui_xml)

        return {
            "output_dir": abs_out,
            "scrivx_path": scrivx_path,
            "exported_items": counts["folders"] + counts["scenes"],
            "folders": counts["folders"],
            "scenes": counts["scenes"],
            "format_version": "Scrivener 3",
            "title": proj_title,
            "warnings": warnings,
        }


__all__ = [
    "rtf_to_markdown",
    "markdown_to_rtf",
    "ScrivenerImporter",
    "ScrivenerExporter",
]
