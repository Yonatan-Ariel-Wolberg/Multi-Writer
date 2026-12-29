"""
Multi-Writer — FormatBridge & FileCompass: Universal 15-Format Ingestion Router
==============================================================================
Module:       multi_writer.core.universal_import
Layer:        Core — Universal Multi-Format Importer
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (csv, dataclasses, html, html.parser, io, json, os,
              pathlib, re, xml.etree.ElementTree, zipfile);
              `multi_writer.core.{logging_utils,ole2_reader,scrivener_io,security}`

Purpose:
    Auto-detects and ingests 15+ document, academic, slide, tabular, e-book,
    notebook, and citation formats completely offline via `import_any_input()`:
    `.md`/`.txt`, `.tex`/`.ltx` (single or multi-file), `.zip` LaTeX archives,
    `.docx`/`.dotx`, legacy OLE2 `.doc`/`.dot`, `.odt`/`.ott`, `.scriv`,
    `.pptx`/`.potx`, `.xlsx`/`.csv`/`.tsv`, `.epub`, `.html`/`.htm`, `.rtf`,
    `.ipynb`, `.bib`, and `.ris`.

Security & Rootless Invariants:
    - 100% offline, pure-stdlib resilient (zero external office binaries).
    - Pre-flight archive guard blocks Zip-Slip, symlinks, streamed Zip-Bombs,
      encrypted OLE2 payloads, and XML `<!DOCTYPE`/`<!ENTITY` XXE attacks
      before XML parsing; HTML inputs pass `HTMLSanitizer`.

Key Exports:
    - `SUPPORTED_INPUT_EXTENSIONS`, `UniversalImportError`, `ImportedDocument`,
      `detect_input_format`, `import_any_input`
"""

from __future__ import annotations

import csv
import html
import io
import json
import os
import pathlib
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from .logging_utils import get_logger, log_suppressed
from .ole2_reader import (
    Ole2CorruptError,
    Ole2EncryptedError,
    Ole2Error,
    extract_ole2_word_text,
)
from .security import HTMLSanitizer, PathSecurity, SecurityError

_logger = get_logger("core.universal_import")

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_XML_XXE_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_XXE_TEXT_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")
_CTRL_KEEP_WS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

MAX_ARCHIVE_FILES: int = 4_000
MAX_MEMBER_BYTES: int = 50 * 1024 * 1024     # 50 MiB per member
MAX_TOTAL_BYTES: int = 150 * 1024 * 1024     # 150 MiB total uncompressed
MAX_COMPRESSION_RATIO: float = 200.0         # guard on >1 MiB untrusted ZIP entries
MAX_LATEX_INCLUDE_NODES: int = 256
MAX_LATEX_INCLUDE_DEPTH: int = 16
MAX_PDF_STREAM_BYTES: int = 32 * 1024 * 1024          # 32 MiB per PDF stream
MAX_PDF_TOTAL_DECOMPRESSED_BYTES: int = 50 * 1024 * 1024  # 50 MiB cumulative across all streams
MAX_PDF_DECOMPRESSION_RATIO: float = 100.0            # 100:1 max expansion (>256 KiB)

SUPPORTED_INPUT_EXTENSIONS: Tuple[str, ...] = (
    ".md", ".markdown", ".txt",
    ".tex", ".ltx",
    ".zip",
    ".docx", ".dotx", ".dot", ".doc",
    ".odt", ".ott",
    ".scriv", ".scrivx",
    ".pptx", ".potx",
    ".xlsx", ".csv", ".tsv",
    ".epub",
    ".pdf",
    ".html", ".htm",
    ".rtf",
    ".ipynb",
    ".bib", ".ris",
)


class UniversalImportError(ValueError):
    """Fail-closed exception raised when an input cannot be safely imported."""

    def __init__(self, message: str, *, error_code: str = "MW-E009") -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass
class ImportedDocument:
    """Normalized output of `import_any_input()` ready for any Multi-Writer editor or Binder."""

    source_path: str
    detected_format: str
    title: str
    markdown: str
    plain_text: str
    sections: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_path": self.source_path,
            "detected_format": self.detected_format,
            "title": self.title,
            "markdown": self.markdown,
            "plain_text": self.plain_text,
            "sections": list(self.sections),
            "metadata": dict(self.metadata),
            "warnings": list(self.warnings),
        }


# ---------------------------------------------------------------------------
# Shared Defensive Helpers (Text Decoding, Markdown/Plain Cleanup, Safe ZIP/XML)
# ---------------------------------------------------------------------------


def _clean_text(text: str) -> str:
    s = str(text or "")
    s = _SURROGATE_RE.sub("\ufffd", s)
    s = _CTRL_KEEP_WS_RE.sub("", s)
    return s.replace("\r\n", "\n").replace("\r", "\n")


def _decode_text_bytes(raw: bytes) -> str:
    if not raw:
        return ""
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return _clean_text(raw.decode("utf-32", errors="replace"))
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return _clean_text(raw.decode("utf-16", errors="replace"))
    if raw.startswith(b"\xef\xbb\xbf"):
        return _clean_text(raw.decode("utf-8-sig", errors="replace"))
    try:
        return _clean_text(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return _clean_text(raw.decode("cp1252", errors="replace"))


def _strip_fenced_code_linear(text: str) -> str:
    """Strictly O(N) unwrapping of ```` ```lang\n...``` ```` fences."""
    if "```" not in text:
        return text
    out: List[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        idx = text.find("```", pos)
        if idx == -1:
            out.append(text[pos:])
            break
        nl = text.find("\n", idx + 3)
        if nl == -1:
            out.append(text[pos:])
            break
        close = text.find("```", nl + 1)
        if close == -1:
            out.append(text[pos:])
            break
        out.append(text[pos:idx])
        out.append(text[nl + 1 : close])
        pos = close + 3
    return "".join(out)


def _strip_md_links_linear(text: str, *, images: bool) -> str:
    """Strictly O(N) monotonic close-watermark scanner replacing ``![alt](url)`` or ``[label](url)``."""
    open_tok = "![" if images else "["
    if open_tok not in text or "](" not in text:
        return text
    out: List[str] = []
    pos = 0
    n = len(text)
    olen = len(open_tok)
    next_rb = -2
    next_rp = -2
    while pos < n:
        idx = text.find(open_tok, pos)
        if idx == -1:
            out.append(text[pos:])
            break
        if next_rb != -1 and next_rb < idx + olen:
            next_rb = text.find("]", idx + olen)
        if next_rb == -1:
            out.append(text[pos:])
            break
        if (not images and next_rb == idx + olen) or next_rb + 1 >= n or text[next_rb + 1] != "(":
            out.append(text[pos : idx + olen])
            pos = idx + olen
            continue
        if next_rp != -1 and next_rp < next_rb + 2:
            next_rp = text.find(")", next_rb + 2)
        if next_rp == -1:
            out.append(text[pos:])
            break
        out.append(text[pos:idx])
        out.append(text[idx + olen : next_rb])
        pos = next_rp + 1
    return "".join(out)


def _markdown_to_plain(md: str) -> str:
    txt = _strip_fenced_code_linear(md or "")
    txt = _strip_md_links_linear(txt, images=True)
    txt = _strip_md_links_linear(txt, images=False)
    txt = re.sub(r"(?m)^#{1,6}\s+", "", txt)
    txt = re.sub(r"[*_`~]+", "", txt)
    return txt.strip()


_BARE_HTML5_DOCTYPE_BYTES_RE = re.compile(rb"<!\s*DOCTYPE\s+html\s*>", re.IGNORECASE)
_BARE_HTML5_DOCTYPE_TEXT_RE = re.compile(r"<!\s*DOCTYPE\s+html\s*>", re.IGNORECASE)
_XML_ARCHIVE_SCREEN_EXTS = (".xml", ".rels", ".xhtml", ".opf", ".ncx", ".svg", ".rdf")


def _assert_no_xml_xxe(
    xml_bytes: bytes,
    label: str = "xml",
    *,
    allow_bare_html5_doctype: bool = False,
) -> None:
    """Reject DOCTYPE/ENTITY declarations fail-closed across all encodings (UTF-8/16/32 + NUL-stripped)."""
    if not xml_bytes:
        return
    raw_check = _BARE_HTML5_DOCTYPE_BYTES_RE.sub(b"", xml_bytes) if allow_bare_html5_doctype else xml_bytes
    if _XML_XXE_RE.search(raw_check):
        raise UniversalImportError(
            f"Blocked unsafe XML DOCTYPE/ENTITY declaration inside {label!r} (XXE/Billion-Laughs guard).",
            error_code="MW-E008",
        )
    if b"\x00" in xml_bytes:
        nul_stripped = xml_bytes.replace(b"\x00", b"")
        if allow_bare_html5_doctype:
            nul_stripped = _BARE_HTML5_DOCTYPE_BYTES_RE.sub(b"", nul_stripped)
        if _XML_XXE_RE.search(nul_stripped):
            raise UniversalImportError(
                f"Blocked unsafe XML DOCTYPE/ENTITY declaration inside {label!r} (XXE/Billion-Laughs guard).",
                error_code="MW-E008",
            )
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        decoded = xml_bytes.decode(enc, errors="replace")
        if allow_bare_html5_doctype:
            decoded = _BARE_HTML5_DOCTYPE_TEXT_RE.sub("", decoded)
        if _XML_XXE_TEXT_RE.search(decoded):
            raise UniversalImportError(
                f"Blocked unsafe XML DOCTYPE/ENTITY declaration inside {label!r} (XXE/Billion-Laughs guard).",
                error_code="MW-E008",
            )
        if enc.startswith("utf-16") and len(xml_bytes) > 1:
            shifted = xml_bytes[1:].decode(enc, errors="replace")
            if allow_bare_html5_doctype:
                shifted = _BARE_HTML5_DOCTYPE_TEXT_RE.sub("", shifted)
            if _XML_XXE_TEXT_RE.search(shifted):
                raise UniversalImportError(
                    f"Blocked unsafe XML DOCTYPE/ENTITY declaration inside {label!r} (XXE/Billion-Laughs guard).",
                    error_code="MW-E008",
                )


def _screen_zip_xml_members(
    members: Dict[str, bytes],
    *,
    allow_xhtml_html5_doctype: bool = False,
) -> None:
    """Screen ALL XML-family archive members AND any non-XML-extension targets referenced from .rels/.opf."""
    screened: Set[str] = set()
    for mname, mbytes in members.items():
        low = mname.lower()
        if low.endswith(_XML_ARCHIVE_SCREEN_EXTS):
            allow_h5 = allow_xhtml_html5_doctype and low.endswith(".xhtml")
            _assert_no_xml_xxe(mbytes, mname, allow_bare_html5_doctype=allow_h5)
            screened.add(mname)

    # Also screen any non-XML-extension targets referenced from .rels or .opf manifests
    for mname, mbytes in members.items():
        low = mname.lower()
        if low.endswith(".rels"):
            try:
                rels_root = ET.fromstring(mbytes)
            except ET.ParseError as exc:
                log_suppressed(_logger, f"Skipped malformed .rels during XXE target scan: {mname!r}", exc)
                continue
            rels_dir = posixpath.dirname(mname)
            base_dir = posixpath.dirname(rels_dir) if posixpath.basename(rels_dir).lower() == "_rels" else rels_dir
            for rel_el in rels_root.iter():
                if _local_tag(rel_el.tag) != "Relationship":
                    continue
                t_mode = str(rel_el.attrib.get("TargetMode") or "").strip().lower()
                if t_mode == "external":
                    continue
                target = str(rel_el.attrib.get("Target") or "").replace("\\", "/").strip()
                if not target or "://" in target:
                    continue
                if target.startswith("/"):
                    cand = posixpath.normpath(target.lstrip("/"))
                elif base_dir:
                    cand = posixpath.normpath(posixpath.join(base_dir, target))
                else:
                    cand = posixpath.normpath(target)
                if cand in members and cand not in screened:
                    _assert_no_xml_xxe(members[cand], cand)
                    screened.add(cand)
        elif low.endswith(".opf"):
            try:
                opf_root = ET.fromstring(mbytes)
            except ET.ParseError as exc:
                log_suppressed(_logger, f"Skipped malformed .opf during XXE target scan: {mname!r}", exc)
                continue
            opf_dir = posixpath.dirname(mname)
            for item_el in opf_root.iter():
                if _local_tag(item_el.tag) != "item":
                    continue
                href = str(item_el.attrib.get("href") or "").replace("\\", "/").strip()
                if not href or "://" in href:
                    continue
                cand = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                if cand in members and cand not in screened:
                    _assert_no_xml_xxe(members[cand], cand)
                    screened.add(cand)


def _parse_xml_bytes_safe(xml_bytes: bytes, label: str = "xml") -> ET.Element:
    """Reject DOCTYPE/ENTITY declarations fail-closed across all encodings before parsing XML via ElementTree."""
    _assert_no_xml_xxe(xml_bytes, label)
    try:
        return ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise UniversalImportError(f"Malformed XML inside {label!r}: {exc}", error_code="MW-E009") from exc


def _read_hardened_zip(
    zip_path: str,
    *,
    max_files: int = MAX_ARCHIVE_FILES,
    max_member_bytes: int = MAX_MEMBER_BYTES,
    max_total_bytes: int = MAX_TOTAL_BYTES,
    max_ratio: float = MAX_COMPRESSION_RATIO,
) -> Dict[str, bytes]:
    """
    Validate and read a ZIP archive strictly in-memory enforcing Zip-Slip, symlink,
    duplicate-member, and streamed Zip-Bomb caps before touching any payload.
    """
    if not zipfile.is_zipfile(zip_path):
        raise UniversalImportError(f"Not a valid ZIP archive: {os.path.basename(zip_path)!r}", error_code="MW-E009")

    members: Dict[str, bytes] = {}
    total_streamed = 0
    seen_lower: Set[str] = set()

    try:
        zf_ctx = zipfile.ZipFile(zip_path, "r")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
        raise UniversalImportError(
            f"Corrupt or unreadable ZIP archive {os.path.basename(zip_path)!r}: {exc}",
            error_code="MW-E009",
        ) from exc

    with zf_ctx as zf:
        try:
            infos = zf.infolist()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
            raise UniversalImportError(
                f"Corrupt ZIP directory in {os.path.basename(zip_path)!r}: {exc}",
                error_code="MW-E009",
            ) from exc
        if len(infos) > max_files:
            raise UniversalImportError(
                f"Zip-Bomb protection: archive has {len(infos)} entries (limit: {max_files}).",
                error_code="MW-E008",
            )

        for info in infos:
            raw_name = info.filename
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise UniversalImportError(
                    f"Zip-Slip protection: symlink entry {raw_name!r} rejected.",
                    error_code="MW-E008",
                )
            norm = raw_name.replace("\\", "/")
            if (
                "\x00" in norm
                or norm.startswith("/")
                or (len(norm) >= 2 and norm[1] == ":")
                or any(p == ".." for p in norm.split("/"))
            ):
                raise UniversalImportError(
                    f"Zip-Slip protection: unsafe member path {raw_name!r} rejected.",
                    error_code="MW-E008",
                )
            if info.is_dir():
                continue

            low = posixpath.normpath(norm).lstrip("/").lower()
            if low in seen_lower:
                raise UniversalImportError(
                    f"Archive contains duplicate/colliding member {raw_name!r}.",
                    error_code="MW-E008",
                )
            seen_lower.add(low)

            if info.file_size > max_member_bytes:
                raise UniversalImportError(
                    f"Zip-Bomb protection: member {raw_name!r} exceeds {max_member_bytes} bytes.",
                    error_code="MW-E008",
                )
            if (
                max_ratio > 0
                and info.file_size > 1024 * 1024
                and info.compress_size > 0
                and (info.file_size / info.compress_size) > max_ratio
            ):
                raise UniversalImportError(
                    f"Zip-Bomb protection: suspicious compression ratio on {raw_name!r}.",
                    error_code="MW-E008",
                )

            chunks: List[bytes] = []
            member_read = 0
            try:
                with zf.open(info, "r") as src:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        member_read += len(chunk)
                        total_streamed += len(chunk)
                        if member_read > max_member_bytes:
                            raise UniversalImportError(
                                f"Zip-Bomb protection: streamed member {raw_name!r} exceeded {max_member_bytes} bytes.",
                                error_code="MW-E008",
                            )
                        if total_streamed > max_total_bytes:
                            raise UniversalImportError(
                                f"Zip-Bomb protection: total uncompressed size exceeded {max_total_bytes} bytes.",
                                error_code="MW-E008",
                            )
                        chunks.append(chunk)
            except UniversalImportError:
                raise
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
                raise UniversalImportError(
                    f"Corrupt or unreadable ZIP archive member {raw_name!r}: {exc}",
                    error_code="MW-E009",
                ) from exc
            members[norm] = b"".join(chunks)

    return members


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _format_markdown_table(rows: List[List[str]]) -> str:
    if not rows:
        return ""
    col_count = max(len(r) for r in rows)
    if col_count == 0:
        return ""

    def _cell(val: str) -> str:
        return _clean_text(val).replace("\n", " ").replace("|", "\\|").strip()

    norm_rows = [
        [_cell(r[c]) if c < len(r) else "" for c in range(col_count)]
        for r in rows
    ]
    header = norm_rows[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in range(col_count)) + " |",
    ]
    for row in norm_rows[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# HTML -> Markdown Converter (Always Called After HTMLSanitizer)
# ---------------------------------------------------------------------------


class _SimpleHtmlToMarkdown(HTMLParser):
    """Lightweight HTMLParser converting sanitized HTML/XHTML into clean Markdown."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._blocks: List[str] = []
        self._buf: List[str] = []
        self._heading_level: int = 0
        self._in_pre: bool = False
        self._list_stack: List[Tuple[str, int]] = []
        self._href_stack: List[str] = []
        self._title_parts: List[str] = []
        self._in_title: bool = False
        self._in_table: bool = False
        self._table_rows: List[List[str]] = []
        self._cur_row: List[str] = []
        self._cur_cell: List[str] = []
        self._in_cell: bool = False

    def _emit(self, txt: str) -> None:
        if self._in_title:
            self._title_parts.append(txt)
            return
        if self._in_cell:
            self._cur_cell.append(txt)
        else:
            self._buf.append(txt)

    def _flush(self) -> None:
        if not self._buf:
            return
        raw = "".join(self._buf)
        self._buf = []
        if self._in_pre:
            self._blocks.append(f"```\n{raw.rstrip()}\n```")
            return
        text = re.sub(r"[ \t]+", " ", raw).strip()
        if not text:
            return
        if self._heading_level > 0:
            self._blocks.append(f"{'#' * self._heading_level} {text}")
            self._heading_level = 0
        else:
            self._blocks.append(text)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        if t == "title":
            self._in_title = True
            return
        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush()
            self._heading_level = int(t[1])
        elif t in ("p", "div", "section", "article"):
            self._flush()
        elif t == "br":
            self._emit("\n")
        elif t == "hr":
            self._flush()
            self._blocks.append("---")
        elif t == "pre":
            self._flush()
            self._in_pre = True
        elif t == "code" and not self._in_pre:
            self._emit("`")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t == "blockquote":
            self._flush()
            self._emit("> ")
        elif t == "ul":
            self._flush()
            self._list_stack.append(("ul", 0))
        elif t == "ol":
            self._flush()
            self._list_stack.append(("ol", 0))
        elif t == "li":
            self._flush()
            indent = "  " * max(0, len(self._list_stack) - 1)
            if self._list_stack and self._list_stack[-1][0] == "ol":
                kind, num = self._list_stack[-1]
                num += 1
                self._list_stack[-1] = (kind, num)
                self._emit(f"{indent}{num}. ")
            else:
                self._emit(f"{indent}- ")
        elif t == "a":
            self._href_stack.append(attr_map.get("href", ""))
            self._emit("[")
        elif t == "img":
            alt = attr_map.get("alt", "")
            src = attr_map.get("src", "")
            if src:
                self._emit(f"![{alt}]({src})")
        elif t == "table":
            self._flush()
            self._in_table = True
            self._table_rows = []
        elif t == "tr" and self._in_table:
            self._cur_row = []
        elif t in ("th", "td") and self._in_table:
            self._in_cell = True
            self._cur_cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
            return
        if t in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "section", "article", "li", "blockquote"):
            self._flush()
        elif t == "pre":
            self._flush()
            self._in_pre = False
        elif t == "code" and not self._in_pre:
            self._emit("`")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t in ("ul", "ol"):
            self._flush()
            if self._list_stack:
                self._list_stack.pop()
        elif t == "a":
            href = self._href_stack.pop() if self._href_stack else ""
            self._emit(f"]({href})" if href else "]")
        elif t in ("th", "td") and self._in_cell:
            self._cur_row.append("".join(self._cur_cell).strip())
            self._cur_cell = []
            self._in_cell = False
        elif t == "tr" and self._in_table:
            if self._cur_row:
                self._table_rows.append(self._cur_row)
            self._cur_row = []
        elif t == "table" and self._in_table:
            self._in_table = False
            if self._table_rows:
                self._blocks.append(_format_markdown_table(self._table_rows))
            self._table_rows = []

    def handle_data(self, data: str) -> None:
        self._emit(data)

    def get_result(self) -> Tuple[str, str]:
        self._flush()
        title = "".join(self._title_parts).strip()
        return title, "\n\n".join(b for b in self._blocks if b.strip())


def _strip_html_tags_linear(text: str) -> str:
    """Strictly O(N) HTML tag stripper immune to unclosed ``<`` repetitions."""
    if "<" not in text:
        return text
    out: List[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        lt = text.find("<", pos)
        if lt == -1:
            out.append(text[pos:])
            break
        gt = text.find(">", lt + 1)
        if gt == -1:
            out.append(text[pos:])
            break
        if gt == lt + 1:
            out.append(text[pos : gt + 1])
            pos = gt + 1
            continue
        out.append(text[pos:lt])
        pos = gt + 1
    return "".join(out)


def _extract_html_title_linear(raw_html: str) -> str:
    """Strictly O(N) `<title>...</title>` extractor immune to repeated unclosed `<title>` tags."""
    src = raw_html or ""
    if not src:
        return ""
    low = src.lower()
    first_close = low.find("</title>")
    if first_close == -1:
        return ""
    n = len(low)
    pos = 0
    next_gt = -2
    while pos < first_close:
        idx = low.find("<title", pos, first_close)
        if idx == -1:
            return ""
        after = idx + 6
        if after < n and (low[after].isalnum() or low[after] == "_"):
            pos = after
            continue
        if next_gt != -1 and next_gt < after:
            next_gt = low.find(">", after)
        if next_gt == -1 or next_gt >= first_close:
            return ""
        close_idx = low.find("</title>", next_gt + 1)
        if close_idx == -1:
            return ""
        return html.unescape(_strip_html_tags_linear(src[next_gt + 1 : close_idx])).strip()
    return ""


def _html_to_markdown_safe(raw_html: str) -> Tuple[str, str]:
    """Extract `<title>` safely in O(N) time, run `HTMLSanitizer.sanitize()`, then convert to Markdown."""
    extracted_title = _extract_html_title_linear(raw_html or "")
    sanitized = HTMLSanitizer.sanitize(raw_html or "")
    parser = _SimpleHtmlToMarkdown()
    parser.feed(sanitized)
    parser.close()
    parsed_title, md = parser.get_result()
    return (extracted_title or parsed_title), _clean_text(md)


# ---------------------------------------------------------------------------
# Format-Specific Importers
# ---------------------------------------------------------------------------


_LATEX_INPUT_RE = re.compile(r"(?<!\\)\\(?:input|include|subfile)\s*\{([^{}\n]+)\}")
_LATEX_TITLE_RE = re.compile(r"\\title(?:\[[^\]]*\])?\s*\{([^{}]+)\}")
_LATEX_AUTHOR_RE = re.compile(r"\\author(?:\[[^\]]*\])?\s*\{([^{}]+)\}")


def _strip_tex_comments(tex: str) -> str:
    if "%" not in tex:
        return tex
    out_lines: List[str] = []
    for line in tex.splitlines():
        if "%" not in line:
            out_lines.append(line)
            continue
        res: List[str] = []
        i = 0
        n = len(line)
        while i < n:
            if line[i] == "\\":
                if i + 1 < n:
                    res.append(line[i : i + 2])
                    i += 2
                    continue
                res.append(line[i])
                i += 1
            elif line[i] == "%":
                break
            else:
                res.append(line[i])
                i += 1
        out_lines.append("".join(res))
    return "\n".join(out_lines)


def _extract_latex_cmd_arg_linear(text: str, cmd: str) -> str:
    """Strictly O(N) extractor for first ``\\cmd[opt?]{arg}`` with flat braces and monotonic close-watermarks."""
    prefix = f"\\{cmd}"
    if prefix not in text:
        return ""
    n = len(text)
    plen = len(prefix)
    pos = 0
    next_rb = -2
    next_ce = -2
    while pos < n:
        idx = text.find(prefix, pos)
        if idx == -1:
            return ""
        cur = idx + plen
        if cur < n and text[cur].isalpha():
            pos = cur
            continue
        if cur < n and text[cur] == "[":
            if next_rb != -1 and next_rb < cur + 1:
                next_rb = text.find("]", cur + 1)
            if next_rb != -1:
                cur = next_rb + 1
            else:
                pos = cur + 1
                continue
        while cur < n and text[cur].isspace():
            cur += 1
        if cur >= n or text[cur] != "{":
            pos = idx + plen
            continue
        if next_ce != -1 and next_ce < cur + 1:
            next_ce = text.find("}", cur + 1)
        if next_ce == -1:
            return ""
        inner = text[cur + 1 : next_ce]
        if "{" not in inner and inner:
            return inner.strip()
        pos = cur + 1
    return ""


def _replace_latex_heading_linear(text: str, cmd: str, md_prefix: str) -> str:
    """Strictly O(N) replacement for ``\\cmd*?[opt?]{inner}`` using monotonic close-watermarks."""
    needle = f"\\{cmd}"
    if needle not in text:
        return text
    out: List[str] = []
    pos = 0
    n = len(text)
    nlen = len(needle)
    next_rb = -2
    next_ce = -2
    while pos < n:
        idx = text.find(needle, pos)
        if idx == -1:
            out.append(text[pos:])
            break
        cur = idx + nlen
        if cur < n and text[cur].isalpha():
            out.append(text[pos:cur])
            pos = cur
            continue
        if cur < n and text[cur] == "*":
            cur += 1
        if cur < n and text[cur] == "[":
            if next_rb != -1 and next_rb < cur + 1:
                next_rb = text.find("]", cur + 1)
            if next_rb != -1:
                cur = next_rb + 1
            else:
                out.append(text[pos : idx + nlen])
                pos = idx + nlen
                continue
        while cur < n and text[cur].isspace():
            cur += 1
        if cur >= n or text[cur] != "{":
            out.append(text[pos : idx + nlen])
            pos = idx + nlen
            continue
        if next_ce != -1 and next_ce < cur + 1:
            next_ce = text.find("}", cur + 1)
        if next_ce == -1:
            out.append(text[pos:])
            break
        if text.find("{", cur + 1, next_ce) != -1:
            out.append(text[pos : cur + 1])
            pos = cur + 1
            continue
        out.append(text[pos:idx])
        out.append(f"\n{md_prefix} {text[cur + 1 : next_ce]}\n")
        pos = next_ce + 1
    return "".join(out)


def _tex_to_markdown(tex: str) -> Tuple[str, str, str]:
    """Convert LaTeX source to readable Markdown and extract `(title, author, markdown)` in O(N) time."""
    cleaned = _strip_tex_comments(_clean_text(tex))
    title = _extract_latex_cmd_arg_linear(cleaned, "title")
    author = _extract_latex_cmd_arg_linear(cleaned, "author")

    body = cleaned
    doc_start = cleaned.find("\\begin{document}")
    if doc_start != -1:
        body_start = doc_start + len("\\begin{document}")
        doc_end = cleaned.find("\\end{document}", body_start)
        if doc_end != -1:
            body = cleaned[body_start:doc_end]

    body = _replace_latex_heading_linear(body, "chapter", "#")
    body = _replace_latex_heading_linear(body, "section", "##")
    body = _replace_latex_heading_linear(body, "subsection", "###")
    body = _replace_latex_heading_linear(body, "subsubsection", "####")
    body = re.sub(r"\\textbf\{([^{}]*)\}", r"**\1**", body)
    body = re.sub(r"\\(?:textit|emph)\{([^{}]*)\}", r"*\1*", body)
    body = re.sub(r"\\texttt\{([^{}]*)\}", r"`\1`", body)
    body = re.sub(r"\\item\b\s*", "- ", body)
    body = re.sub(r"\\(?:maketitle|tableofcontents|newpage|clearpage)\b", "", body)
    body = re.sub(r"\\(?:begin|end)\{(?:itemize|enumerate|abstract|center|quote)\}", "", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return title, author, body


def _expand_latex_filesystem(
    entry_file: str,
    root_dir: str,
    *,
    visited_stack: Set[str],
    included_files: List[str],
    depth: int = 0,
) -> str:
    if depth > MAX_LATEX_INCLUDE_DEPTH or len(included_files) >= MAX_LATEX_INCLUDE_NODES:
        return ""
    real_entry = os.path.realpath(entry_file)
    if real_entry in visited_stack:
        return ""
    visited_stack.add(real_entry)
    try:
        with open(real_entry, "rb") as fh:
            raw = _decode_text_bytes(fh.read())
        rel = os.path.relpath(real_entry, os.path.realpath(root_dir)).replace("\\", "/")
        included_files.append(rel)

        def _resolve_include(m: re.Match) -> str:
            target = m.group(1).strip()
            if not target:
                return ""
            candidates = [target] if target.lower().endswith((".tex", ".ltx")) else [target + ".tex", target + ".ltx", target]
            for cand in candidates:
                for base in (os.path.dirname(real_entry), root_dir):
                    try:
                        joined = PathSecurity.safe_join(root_dir, os.path.relpath(os.path.join(base, cand), root_dir))
                    except (SecurityError, ValueError):
                        continue
                    if os.path.isfile(joined):
                        return _expand_latex_filesystem(
                            joined,
                            root_dir,
                            visited_stack=visited_stack,
                            included_files=included_files,
                            depth=depth + 1,
                        )
            return m.group(0)

        return _LATEX_INPUT_RE.sub(_resolve_include, _strip_tex_comments(raw))
    finally:
        visited_stack.discard(real_entry)


def _import_latex_file(abs_path: str) -> ImportedDocument:
    root_dir = os.path.dirname(abs_path)
    included: List[str] = []
    expanded = _expand_latex_filesystem(abs_path, root_dir, visited_stack=set(), included_files=included)
    title, author, md = _tex_to_markdown(expanded)
    title = title or os.path.splitext(os.path.basename(abs_path))[0]
    sections = [{"title": f, "kind": "latex_file", "content": ""} for f in included]
    return ImportedDocument(
        source_path=abs_path,
        detected_format="latex",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=sections,
        metadata={"author": author, "files_included": included, "multi_file": len(included) > 1},
    )


def _expand_latex_zip_member(
    entry_member: str,
    members: Dict[str, bytes],
    *,
    visited_stack: Set[str],
    included_files: List[str],
    depth: int = 0,
) -> str:
    if depth > MAX_LATEX_INCLUDE_DEPTH or len(included_files) >= MAX_LATEX_INCLUDE_NODES:
        return ""
    if entry_member in visited_stack or entry_member not in members:
        return ""
    visited_stack.add(entry_member)
    try:
        raw = _decode_text_bytes(members[entry_member])
        included_files.append(entry_member)
        entry_dir = posixpath.dirname(entry_member)

        def _resolve_zip_inc(m: re.Match) -> str:
            target = m.group(1).strip().replace("\\", "/")
            if not target or ".." in target.split("/") or target.startswith("/"):
                return ""
            cands = [target] if target.lower().endswith((".tex", ".ltx")) else [target + ".tex", target + ".ltx", target]
            for cand in cands:
                for base in (entry_dir, ""):
                    rel_key = posixpath.normpath(posixpath.join(base, cand)) if base else posixpath.normpath(cand)
                    if rel_key in members:
                        return _expand_latex_zip_member(
                            rel_key,
                            members,
                            visited_stack=visited_stack,
                            included_files=included_files,
                            depth=depth + 1,
                        )
            return m.group(0)

        return _LATEX_INPUT_RE.sub(_resolve_zip_inc, _strip_tex_comments(raw))
    finally:
        visited_stack.discard(entry_member)


def _import_overleaf_zip(abs_path: str) -> ImportedDocument:
    members = _read_hardened_zip(abs_path)
    tex_keys = sorted(k for k in members if k.lower().endswith((".tex", ".ltx")))
    md_keys = sorted(k for k in members if k.lower().endswith((".md", ".markdown")))

    # Prefer main.tex (top-level or shallowest), then any .tex with \documentclass, then shallowest .tex
    if tex_keys:
        main_cand = next((k for k in tex_keys if posixpath.basename(k).lower() == "main.tex"), None)
        if main_cand is None:
            for k in sorted(tex_keys, key=lambda x: (x.count("/"), x)):
                txt = _decode_text_bytes(members[k])
                if "\\documentclass" in txt or "\\begin{document}" in txt:
                    main_cand = k
                    break
        if main_cand is None:
            main_cand = sorted(tex_keys, key=lambda x: (x.count("/"), x))[0]

        included: List[str] = []
        expanded = _expand_latex_zip_member(
            main_cand, members, visited_stack=set(), included_files=included
        )
        title, author, md = _tex_to_markdown(expanded)
        title = title or os.path.splitext(os.path.basename(abs_path))[0]
        return ImportedDocument(
            source_path=abs_path,
            detected_format="overleaf_zip",
            title=title,
            markdown=md,
            plain_text=_markdown_to_plain(md),
            sections=[{"title": f, "kind": "latex_member", "content": ""} for f in included],
            metadata={
                "entry_file": main_cand,
                "author": author,
                "files_included": included,
                "member_count": len(members),
            },
        )

    if md_keys:
        sections: List[Dict[str, Any]] = []
        md_chunks: List[str] = []
        for k in sorted(md_keys, key=lambda x: (x.count("/"), x)):
            body = _decode_text_bytes(members[k]).strip()
            sections.append({"title": k, "kind": "markdown_member", "content": body})
            md_chunks.append(body)
        md = "\n\n".join(c for c in md_chunks if c)
        title = os.path.splitext(os.path.basename(abs_path))[0]
        return ImportedDocument(
            source_path=abs_path,
            detected_format="overleaf_zip",
            title=title,
            markdown=md,
            plain_text=_markdown_to_plain(md),
            sections=sections,
            metadata={"entry_file": md_keys[0], "files_included": md_keys, "member_count": len(members)},
        )

    raise UniversalImportError(
        f"ZIP archive {os.path.basename(abs_path)!r} contains no recognized `.tex` or `.md` manuscript files.",
        error_code="MW-E009",
    )


def _import_ooxml_word(abs_path: str, fmt_name: str) -> ImportedDocument:
    """Pure-stdlib hardened `.docx` / `.dotx` importer (Zip-Bomb + XXE protected)."""
    members = _read_hardened_zip(abs_path)
    if "word/document.xml" not in members:
        raise UniversalImportError(
            f"Malformed {fmt_name.upper()} archive: missing `word/document.xml`.",
            error_code="MW-E009",
        )
    # Validate ALL XML-family members AND any non-XML .rels targets against XXE across all encodings
    _screen_zip_xml_members(members)

    root = _parse_xml_bytes_safe(members["word/document.xml"], "word/document.xml")
    blocks: List[str] = []
    title = ""

    body = next((el for el in root if _local_tag(el.tag) == "body"), root)
    for child in body:
        tag = _local_tag(child.tag)
        if tag == "p":
            style_val = ""
            for sub in child:
                if _local_tag(sub.tag) == "pPr":
                    for pprop in sub:
                        if _local_tag(pprop.tag) == "pStyle":
                            for ak, av in pprop.attrib.items():
                                if _local_tag(ak) == "val":
                                    style_val = av
            run_texts: List[str] = []
            for elem in child.iter():
                ltag = _local_tag(elem.tag)
                if ltag == "t" and elem.text:
                    run_texts.append(elem.text)
                elif ltag == "tab":
                    run_texts.append("\t")
                elif ltag == "br":
                    run_texts.append("\n")
            para = _clean_text("".join(run_texts)).strip()
            if not para:
                continue
            m_head = re.match(r"Heading(\d)", style_val, re.IGNORECASE)
            if m_head:
                lvl = max(1, min(6, int(m_head.group(1))))
                if not title and lvl == 1:
                    title = para
                blocks.append(f"{'#' * lvl} {para}")
            elif style_val.lower() == "title":
                if not title:
                    title = para
                blocks.append(f"# {para}")
            else:
                blocks.append(para)
        elif tag == "tbl":
            rows: List[List[str]] = []
            for tr in child:
                if _local_tag(tr.tag) != "tr":
                    continue
                row_vals: List[str] = []
                for tc in tr:
                    if _local_tag(tc.tag) != "tc":
                        continue
                    cell_txt = "".join(
                        el.text for el in tc.iter() if _local_tag(el.tag) == "t" and el.text
                    )
                    row_vals.append(_clean_text(cell_txt).strip())
                if row_vals:
                    rows.append(row_vals)
            if rows:
                blocks.append(_format_markdown_table(rows))

    md = "\n\n".join(blocks)
    title = title or os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format=fmt_name,
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": title, "kind": fmt_name, "content": md}],
        metadata={"member_count": len(members)},
    )


_OLE2_BOILERPLATE_RE = re.compile(
    r"^(?:Root Entry|WordDocument|1Table|0Table|Data|CompObj|SummaryInformation|"
    r"DocumentSummaryInformation|ObjectPool|MsoDataStore|Microsoft (?:Office )?Word|"
    r"Normal\.dotm?|Times New Roman|Calibri|Cambria|Arial|Heading \d|Default Paragraph Font)$",
    re.IGNORECASE,
)


def _import_legacy_ole2_dot(abs_path: str, ext: str) -> ImportedDocument:
    """
    Pure-Python OLE2 Compound Binary (MS-CFB) `.dot` / `.doc` importer backed by
    `multi_writer.core.ole2_reader.extract_ole2_word_text`:
      - Parses 512-byte MS-CFB header, FAT/DIFAT, Directory, MiniFAT/MiniStream.
      - Rejects `EncryptedPackage` / `EncryptionInfo` / FIB `fEncrypted` cleanly.
      - Enforces strict 32 MiB size and cycle limits.
      - Extracts MS-DOC FIB/piece-table or clean UTF-16LE/CP1252 stream text.
    """
    try:
        ole_res = extract_ole2_word_text(abs_path, strict_cfb=False)
    except Ole2EncryptedError as exc:
        raise UniversalImportError(
            f"Password-protected legacy {ext} document cannot be decrypted offline without its key: {exc}",
            error_code=exc.error_code,
        ) from exc
    except (Ole2CorruptError, Ole2Error) as exc:
        raise UniversalImportError(
            f"Corrupt or unsafe legacy OLE2 {ext} document rejected: {exc}",
            error_code=exc.error_code,
        ) from exc

    md = _clean_text(ole_res.text).strip()
    title = os.path.splitext(os.path.basename(abs_path))[0]
    warnings = list(ole_res.warnings)
    if not warnings:
        warnings.append(
            f"Legacy binary OLE2 `{ext}` document imported via pure-Python MS-CFB reader "
            f"({ole_res.extraction_method}); complex legacy layout formatting is not preserved."
        )
    meta = dict(ole_res.metadata)
    meta["extraction_method"] = ole_res.extraction_method
    meta["streams_found"] = list(ole_res.streams_found)
    meta.setdefault("extracted_segments", len(ole_res.paragraphs))
    return ImportedDocument(
        source_path=abs_path,
        detected_format="dot_legacy" if ext == ".dot" else "doc_legacy",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": title, "kind": "ole2_legacy", "content": md}],
        metadata=meta,
        warnings=warnings,
    )


_PDF_NAME_TOKEN_RE = re.compile(rb"/[^\s<>()\[\]{}/%]+")
_PDF_NAME_HEX_RE = re.compile(rb"#([0-9A-Fa-f]{2})")
_PDF_ENCRYPT_RE = re.compile(rb"/Encrypt(?:\s|%[^\r\n]*[\r\n])*(?:<<|\d+\s+\d+\s+R)")
_PDF_TJ_STR_RE = re.compile(rb"\(((?:\\.|[^\\()])*)\)\s*Tj")
_PDF_TJ_ARR_RE = re.compile(rb"\[([\s\S]{0,8192}?)\]\s*TJ")
_PDF_LIT_RE = re.compile(rb"\(((?:\\.|[^\\()])*)\)")


def _strip_pdf_streams_linear(raw: bytes) -> bytes:
    """Strictly O(N) removal of PDF stream<EOL>...endstream bodies (breaks immediately when endstream absent)."""
    if b"stream" not in raw:
        return raw
    out: List[bytes] = []
    pos = 0
    n = len(raw)
    while pos < n:
        idx = raw.find(b"stream", pos)
        if idx == -1:
            out.append(raw[pos:])
            break
        after = idx + 6
        if after >= n:
            out.append(raw[pos:])
            break
        if raw[after : after + 2] == b"\r\n":
            body_start = after + 2
        elif raw[after] in (10, 13):
            body_start = after + 1
        else:
            out.append(raw[pos:after])
            pos = after
            continue
        end_idx = raw.find(b"endstream", body_start)
        if end_idx == -1:
            out.append(raw[pos:])
            break
        out.append(raw[pos:idx])
        out.append(b"stream\nendstream")
        pos = end_idx + 9
    return b"".join(out)


def _strip_pdf_literal_strings_linear(raw: bytes) -> bytes:
    """Strictly O(N) removal of non-nested PDF literal string payloads ``(...)``."""
    if b"(" not in raw:
        return raw
    out: List[bytes] = []
    pos = 0
    n = len(raw)
    while pos < n:
        idx = raw.find(b"(", pos)
        if idx == -1:
            out.append(raw[pos:])
            break
        j = idx + 1
        closed = False
        restarted = False
        while j < n:
            b = raw[j]
            if b == 92:  # '\\'
                j += 2
                continue
            if b == 40:  # '('
                out.append(raw[pos:j])
                pos = j
                restarted = True
                break
            if b == 41:  # ')'
                out.append(raw[pos:idx])
                out.append(b"()")
                pos = j + 1
                closed = True
                break
            j += 1
        if closed or restarted:
            continue
        out.append(raw[pos:])
        break
    return b"".join(out)


def _iter_pdf_streams_linear(raw: bytes):
    """Strictly O(N) PDF stream iterator yielding ``(header_dict_bytes, body_bytes)`` (breaks immediately if endstream absent)."""
    n = len(raw)
    pos = 0
    while pos < n:
        s_idx = raw.find(b"stream", pos)
        if s_idx == -1:
            break
        after = s_idx + 6
        if after >= n:
            break
        if raw[after : after + 2] == b"\r\n":
            body_start = after + 2
        elif raw[after] in (10, 13):
            body_start = after + 1
        else:
            pos = after
            continue
        e_idx = raw.find(b"endstream", body_start)
        if e_idx == -1:
            break
        body_end = e_idx
        if body_end >= body_start + 2 and raw[body_end - 2 : body_end] == b"\r\n":
            body_end -= 2
        elif body_end > body_start and raw[body_end - 1] in (10, 13):
            body_end -= 1
        ws_end = s_idx
        while ws_end > pos and raw[ws_end - 1] in (9, 10, 12, 13, 32):
            ws_end -= 1
        if ws_end >= pos + 2 and raw[ws_end - 2 : ws_end] == b">>":
            search_lo = max(pos, ws_end - 4096)
            depth = 1
            k = ws_end - 4
            found_start = -1
            while k >= search_lo:
                two = raw[k : k + 2]
                if two == b">>":
                    depth += 1
                    k -= 2
                    continue
                if two == b"<<":
                    depth -= 1
                    if depth == 0:
                        found_start = k
                        break
                    k -= 2
                    continue
                k -= 1
            if found_start != -1:
                yield raw[found_start:ws_end], raw[body_start:body_end]
        pos = e_idx + 9


def _decode_pdf_name_escapes(raw: bytes) -> bytes:
    """Decode ISO 32000-1 `#XX` hex escapes inside PDF name tokens (e.g., `/#45ncrypt` -> `/Encrypt`)."""
    if b"#" not in raw:
        return raw
    return _PDF_NAME_TOKEN_RE.sub(
        lambda m: _PDF_NAME_HEX_RE.sub(lambda hm: bytes([int(hm.group(1), 16)]), m.group(0))
        if b"#" in m.group(0)
        else m.group(0),
        raw,
    )


def _has_pdf_encryption_marker(raw: bytes) -> bool:
    """Fail-closed encryption check covering direct dicts (`/Encrypt<<`), `#XX` escapes, and XRef streams."""
    stripped = _strip_pdf_streams_linear(raw)
    stripped = _strip_pdf_literal_strings_linear(stripped)
    decoded_structural = _decode_pdf_name_escapes(stripped)
    if _PDF_ENCRYPT_RE.search(decoded_structural):
        return True
    # Secondary structural verification via pdf_toolkit parser (catches trailer/XRef /Encrypt cleanly)
    try:
        from ..references.pdf_toolkit import PdfEncryptionError, _ParsedPdfDocument, _assert_input_pdf_safe

        _assert_input_pdf_safe(raw, label="PDF import")
        _ParsedPdfDocument(raw)
    except Exception as exc:
        if exc.__class__.__name__ == "PdfEncryptionError":
            return True
        log_suppressed(_logger, "Non-fatal pdf_toolkit structural check during universal PDF import", exc)
    return False


def _decompress_pdf_flate_bounded(compressed: bytes, total_decompressed: List[int]) -> bytes:
    """Stream-decompress a PDF FlateDecode stream under strict per-stream, ratio, and total byte caps."""
    decomp = zlib.decompressobj()
    chunks: List[bytes] = []
    stream_out = 0
    comp_len = len(compressed)
    pending = compressed

    while True:
        piece = decomp.decompress(pending, 65536)
        pending = decomp.unconsumed_tail
        if piece:
            n_piece = len(piece)
            stream_out += n_piece
            total_decompressed[0] += n_piece
            if stream_out > MAX_PDF_STREAM_BYTES:
                raise UniversalImportError(
                    f"PDF FlateDecode stream exceeds safe decompression cap ({MAX_PDF_STREAM_BYTES} bytes).",
                    error_code="MW-E008",
                )
            if total_decompressed[0] > MAX_PDF_TOTAL_DECOMPRESSED_BYTES:
                raise UniversalImportError(
                    f"PDF cumulative FlateDecode decompression exceeds safe cap ({MAX_PDF_TOTAL_DECOMPRESSED_BYTES} bytes).",
                    error_code="MW-E008",
                )
            if stream_out > 256 * 1024 and comp_len > 0:
                ratio = stream_out / float(comp_len)
                if ratio > MAX_PDF_DECOMPRESSION_RATIO:
                    raise UniversalImportError(
                        f"PDF FlateDecode compression ratio ({ratio:.1f}x) exceeds safe cap ({MAX_PDF_DECOMPRESSION_RATIO:.0f}x).",
                        error_code="MW-E008",
                    )
            chunks.append(piece)
        if not pending:
            break

    tail = decomp.flush(65536)
    if tail:
        stream_out += len(tail)
        total_decompressed[0] += len(tail)
        if (
            stream_out > MAX_PDF_STREAM_BYTES
            or total_decompressed[0] > MAX_PDF_TOTAL_DECOMPRESSED_BYTES
            or (stream_out > 256 * 1024 and comp_len > 0 and (stream_out / float(comp_len)) > MAX_PDF_DECOMPRESSION_RATIO)
        ):
            raise UniversalImportError(
                "PDF FlateDecode stream exceeded safe decompression or ratio cap.",
                error_code="MW-E008",
            )
        chunks.append(tail)

    return b"".join(chunks)


def _unescape_pdf_literal(raw_lit: bytes) -> str:
    out = bytearray()
    i = 0
    n = len(raw_lit)
    while i < n:
        b = raw_lit[i]
        if b == ord("\\") and i + 1 < n:
            nxt = raw_lit[i + 1]
            if nxt in (ord("("), ord(")"), ord("\\")):
                out.append(nxt)
                i += 2
            elif nxt == ord("n"):
                out.append(ord("\n"))
                i += 2
            elif nxt == ord("r"):
                out.append(ord("\r"))
                i += 2
            elif nxt == ord("t"):
                out.append(ord("\t"))
                i += 2
            elif ord("0") <= nxt <= ord("7"):
                oct_digits = bytes([nxt])
                j = i + 2
                while j < min(i + 4, n) and ord("0") <= raw_lit[j] <= ord("7"):
                    oct_digits += bytes([raw_lit[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
            else:
                out.append(nxt)
                i += 2
        else:
            out.append(b)
            i += 1
    return out.decode("cp1252", errors="replace")


def _extract_pdf_text_stdlib(raw: bytes) -> List[str]:
    """Pure-stdlib PDF content-stream text extractor (supports uncompressed & bounded FlateDecode)."""
    lines: List[str] = []
    total_decompressed = [0]
    for raw_hdr, body in _iter_pdf_streams_linear(raw):
        hdr = _decode_pdf_name_escapes(raw_hdr)
        if b"/FlateDecode" in hdr:
            try:
                body = _decompress_pdf_flate_bounded(body, total_decompressed)
            except zlib.error as exc:
                log_suppressed(_logger, "Skipped non-text or malformed FlateDecode PDF stream", exc)
                continue
        if b"BT" not in body or (b"Tj" not in body and b"TJ" not in body):
            continue
        stream_chunks: List[str] = []
        for tm in _PDF_TJ_STR_RE.finditer(body):
            txt = _clean_text(_unescape_pdf_literal(tm.group(1))).strip()
            if txt:
                stream_chunks.append(txt)
        for am in _PDF_TJ_ARR_RE.finditer(body):
            parts = [_unescape_pdf_literal(lm.group(1)) for lm in _PDF_LIT_RE.finditer(am.group(1))]
            joined = _clean_text("".join(parts)).strip()
            if joined:
                stream_chunks.append(joined)
        if stream_chunks:
            lines.append("\n".join(stream_chunks))
    return lines


def _import_pdf(abs_path: str) -> ImportedDocument:
    """
    Hardened `.pdf` importer:
      - Enforces size cap and `%PDF-` magic verification.
      - Detects password-encrypted PDFs (`/Encrypt`, `/#45ncrypt`, `/Encrypt<<`, XRef `/Encrypt`)
        and raises structured `UniversalImportError(..., error_code="MW-E018")`.
      - Extracts readable text cleanly via bounded pure-stdlib stream decoding.
    """
    with open(abs_path, "rb") as fh:
        raw = fh.read(MAX_MEMBER_BYTES + 1)
    if len(raw) > MAX_MEMBER_BYTES:
        raise UniversalImportError(
            f"PDF file exceeds maximum import size ({MAX_MEMBER_BYTES} bytes).",
            error_code="MW-E008",
        )
    if b"%PDF-" not in raw[:1024]:
        raise UniversalImportError(
            f"Invalid PDF file header in {os.path.basename(abs_path)!r}.",
            error_code="MW-E009",
        )
    if _has_pdf_encryption_marker(raw):
        raise UniversalImportError(
            "Password-protected or encrypted PDF detected: a password is required before importing. "
            "Decrypt the PDF first and retry with an unlocked copy.",
            error_code="MW-E018",
        )

    page_chunks = _extract_pdf_text_stdlib(raw)
    md = "\n\n".join(c for c in page_chunks if c.strip()).strip()
    title = os.path.splitext(os.path.basename(abs_path))[0]
    m_title = re.search(rb"/Title\s*\(((?:\\.|[^\\()])+)\)", raw)
    if m_title:
        cand_title = _clean_text(_unescape_pdf_literal(m_title.group(1))).strip()
        if cand_title:
            title = cand_title

    page_count = len(re.findall(rb"/Type\s*/Page\b(?!s)", raw)) or max(1, len(page_chunks))
    warnings: List[str] = []
    if not md:
        warnings.append("PDF contained no extractable text streams (scanned image-only PDF requires OCR).")
    return ImportedDocument(
        source_path=abs_path,
        detected_format="pdf",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": f"Page {i}", "kind": "pdf_page", "content": ch} for i, ch in enumerate(page_chunks, 1)],
        metadata={"page_count": page_count, "encrypted": False},
        warnings=warnings,
    )


def _import_odf_text(abs_path: str, fmt_name: str) -> ImportedDocument:
    """Hardened pure-stdlib OASIS ODF 1.2 `.odt` / `.ott` importer."""
    members = _read_hardened_zip(abs_path)
    if "content.xml" not in members:
        raise UniversalImportError(
            f"Malformed {fmt_name.upper()} archive: missing `content.xml`.",
            error_code="MW-E009",
        )
    # Screen ALL XML-family members AND any non-XML targets across all encodings
    _screen_zip_xml_members(members)
    root = _parse_xml_bytes_safe(members["content.xml"], "content.xml")
    blocks: List[str] = []
    title = ""

    text_body = next((el for el in root.iter() if _local_tag(el.tag) == "text"), root)
    for child in text_body:
        tag = _local_tag(child.tag)
        if tag == "h":
            lvl_raw = next((av for ak, av in child.attrib.items() if _local_tag(ak) == "outline-level"), "1")
            lvl = max(1, min(6, int(lvl_raw) if str(lvl_raw).isdigit() else 1))
            txt = _clean_text("".join(child.itertext())).strip()
            if txt:
                if not title and lvl == 1:
                    title = txt
                blocks.append(f"{'#' * lvl} {txt}")
        elif tag == "p":
            txt = _clean_text("".join(child.itertext())).strip()
            if txt:
                blocks.append(txt)
        elif tag == "list":
            items: List[str] = []
            for li in child:
                if _local_tag(li.tag) == "list-item":
                    txt = _clean_text("".join(li.itertext())).strip()
                    if txt:
                        items.append(f"- {txt}")
            if items:
                blocks.append("\n".join(items))
        elif tag == "table":
            rows: List[List[str]] = []
            for tr in child:
                if _local_tag(tr.tag) != "table-row":
                    continue
                row = [
                    _clean_text("".join(tc.itertext())).strip()
                    for tc in tr
                    if _local_tag(tc.tag) == "table-cell"
                ]
                if row:
                    rows.append(row)
            if rows:
                blocks.append(_format_markdown_table(rows))

    md = "\n\n".join(blocks)
    title = title or os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format=fmt_name,
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": title, "kind": fmt_name, "content": md}],
        metadata={"member_count": len(members)},
    )


def _import_scrivener(abs_path: str) -> ImportedDocument:
    """Import a Scrivener 2/3 `.scriv` bundle directory, direct `.scrivx` manifest file, or zipped `.scriv` cleanly."""
    from .scrivener_io import rtf_to_markdown

    sections: List[Dict[str, Any]] = []
    md_parts: List[str] = []
    is_direct_scrivx = os.path.isfile(abs_path) and abs_path.lower().endswith(".scrivx")
    scriv_root = os.path.dirname(abs_path) if is_direct_scrivx else abs_path
    title = os.path.splitext(os.path.basename(abs_path.rstrip("/\\")))[0]

    if is_direct_scrivx or os.path.isdir(abs_path):
        binder_order: List[Tuple[str, str]] = []
        sx_rel: Optional[str] = None
        if is_direct_scrivx:
            sx_rel = os.path.basename(abs_path)
        else:
            scrivx_files = sorted(
                fn for fn in os.listdir(scriv_root) if fn.lower().endswith(".scrivx") and not fn.startswith(".")
            )
            if scrivx_files:
                folder_stem = os.path.basename(scriv_root.rstrip("/\\"))
                if folder_stem.lower().endswith(".scriv"):
                    folder_stem = folder_stem[:-6]
                sx_rel = next(
                    (cand for cand in scrivx_files if cand[:-7].lower() == folder_stem.lower()),
                    scrivx_files[0],
                )
        if sx_rel:
            sx_path = PathSecurity.safe_join(scriv_root, sx_rel)
            with open(sx_path, "rb") as fh:
                sx_root = _parse_xml_bytes_safe(fh.read(), sx_rel)
            for bi in sx_root.iter("BinderItem"):
                b_uuid = str(bi.attrib.get("UUID") or bi.attrib.get("ID") or "").strip()
                t_el = bi.find("Title")
                b_title = _clean_text(t_el.text if t_el is not None and t_el.text else b_uuid).strip()
                if b_uuid:
                    binder_order.append((b_uuid, b_title))

        files_data = os.path.join(scriv_root, "Files", "Data")
        files_docs = os.path.join(scriv_root, "Files", "Docs")
        if binder_order:
            for b_uuid, b_title in binder_order:
                content_md = ""
                for cand_rel in (
                    os.path.join("Files", "Data", b_uuid, "content.rtf"),
                    os.path.join("Files", "Docs", f"{b_uuid}.rtf"),
                ):
                    try:
                        cand_abs = PathSecurity.safe_join(scriv_root, cand_rel)
                    except SecurityError:
                        continue
                    if os.path.isfile(cand_abs):
                        with open(cand_abs, "rb") as rfh:
                            content_md = _clean_text(rtf_to_markdown(rfh.read())).strip()
                        break
                if content_md:
                    sections.append({"title": b_title, "kind": "scrivener_doc", "content": content_md})
                    md_parts.append(f"## {b_title}\n\n{content_md}")
            if not sections and binder_order:
                for _b_uuid, b_title in binder_order:
                    if b_title:
                        sections.append({"title": b_title, "kind": "scrivener_outline", "content": ""})
                        md_parts.append(f"## {b_title}")
        else:
            for search_dir in (files_data, files_docs):
                if not os.path.isdir(search_dir):
                    continue
                for root, _dirs, files in os.walk(search_dir, followlinks=False):
                    for fn in sorted(files):
                        if fn.lower().endswith(".rtf"):
                            fp = os.path.join(root, fn)
                            if os.path.islink(fp):
                                continue
                            with open(fp, "rb") as rfh:
                                content_md = _clean_text(rtf_to_markdown(rfh.read())).strip()
                            if content_md:
                                sec_title = os.path.splitext(fn)[0]
                                sections.append({"title": sec_title, "kind": "scrivener_doc", "content": content_md})
                                md_parts.append(f"## {sec_title}\n\n{content_md}")
    else:
        members = _read_hardened_zip(abs_path)
        scrivx_members = sorted(
            (m.count("/"), m)
            for m in members
            if m.lower().endswith(".scrivx")
            and not m.lower().startswith("__macosx/")
            and "/__macosx/" not in m.lower()
            and not posixpath.basename(m).startswith("._")
        )
        member_lookup = {m.lower(): raw for m, raw in members.items()}
        if scrivx_members:
            sx_name = scrivx_members[0][1]
            sx_prefix = (posixpath.dirname(sx_name) + "/") if "/" in sx_name else ""
            sx_prefix_low = sx_prefix.lower()
            sx_root = _parse_xml_bytes_safe(members[sx_name], posixpath.basename(sx_name))
            binder_items: List[Tuple[str, str]] = []
            for bi in sx_root.iter("BinderItem"):
                b_uuid = str(bi.attrib.get("UUID") or bi.attrib.get("ID") or "").strip()
                t_el = bi.find("Title")
                b_title = _clean_text(t_el.text if t_el is not None and t_el.text else b_uuid).strip()
                if b_uuid:
                    binder_items.append((b_uuid, b_title))
            for b_uuid, b_title in binder_items:
                u_low = b_uuid.lower()
                raw_rtf = member_lookup.get(f"{sx_prefix_low}files/data/{u_low}/content.rtf") or member_lookup.get(
                    f"{sx_prefix_low}files/docs/{u_low}.rtf"
                )
                if raw_rtf:
                    content_md = _clean_text(rtf_to_markdown(raw_rtf)).strip()
                    if content_md:
                        sections.append({"title": b_title, "kind": "scrivener_doc", "content": content_md})
                        md_parts.append(f"## {b_title}\n\n{content_md}")
            if not sections and binder_items:
                for _b_uuid, b_title in binder_items:
                    if b_title:
                        sections.append({"title": b_title, "kind": "scrivener_outline", "content": ""})
                        md_parts.append(f"## {b_title}")
        else:
            for mname in sorted(members):
                low_m = mname.lower()
                if low_m.endswith(".rtf") and "/snapshots/" not in low_m and "/quicklook/" not in low_m:
                    content_md = _clean_text(rtf_to_markdown(members[mname])).strip()
                    if content_md:
                        sec_title = os.path.splitext(os.path.basename(mname))[0]
                        sections.append({"title": sec_title, "kind": "scrivener_doc", "content": content_md})
                        md_parts.append(f"## {sec_title}\n\n{content_md}")

    md = "\n\n".join(md_parts)
    return ImportedDocument(
        source_path=abs_path,
        detected_format="scrivener",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=sections,
        metadata={"document_count": len(sections)},
    )


def _natural_num_key(name: str) -> Tuple[int, str]:
    m = re.search(r"(\d+)(?!.*\d)", name)
    return (int(m.group(1)) if m else 0, name)


def _import_pptx(abs_path: str, fmt_name: str) -> ImportedDocument:
    """Pure-stdlib hardened `.pptx` / `.potx` importer extracting slides AND speaker notes."""
    members = _read_hardened_zip(abs_path)
    _screen_zip_xml_members(members)
    slide_keys = sorted(
        (k for k in members if re.fullmatch(r"ppt/slides/slide\d+\.xml", k, re.IGNORECASE)),
        key=_natural_num_key,
    )
    if not slide_keys:
        raise UniversalImportError(
            f"Malformed {fmt_name.upper()} presentation: no `ppt/slides/slideN.xml` slides found.",
            error_code="MW-E009",
        )

    sections: List[Dict[str, Any]] = []
    speaker_notes: Dict[int, str] = {}
    md_blocks: List[str] = []
    pres_title = ""

    for idx, skey in enumerate(slide_keys, start=1):
        slide_root = _parse_xml_bytes_safe(members[skey], skey)
        slide_lines: List[str] = []
        for p_el in slide_root.iter():
            if _local_tag(p_el.tag) == "p":
                txt = _clean_text("".join(el.text for el in p_el.iter() if _local_tag(el.tag) == "t" and el.text)).strip()
                if txt:
                    slide_lines.append(txt)

        slide_heading = slide_lines[0] if slide_lines else f"Slide {idx}"
        if idx == 1 and slide_lines:
            pres_title = slide_heading
        body_bullets = slide_lines[1:] if len(slide_lines) > 1 else []

        # Resolve speaker notes via slide .rels first, falling back to notesSlide{idx}.xml
        notes_text = ""
        rels_key = f"ppt/slides/_rels/{posixpath.basename(skey)}.rels"
        notes_member: Optional[str] = None
        if rels_key in members:
            rels_root = _parse_xml_bytes_safe(members[rels_key], rels_key)
            for rel_el in rels_root:
                if _local_tag(rel_el.tag) == "Relationship":
                    rtype = str(rel_el.attrib.get("Type") or "")
                    target = str(rel_el.attrib.get("Target") or "")
                    if "notesSlide" in rtype and target:
                        cand = posixpath.normpath(posixpath.join("ppt/slides", target))
                        if cand in members:
                            notes_member = cand
                            break
        if notes_member is None:
            fallback_note = f"ppt/notesSlides/notesSlide{idx}.xml"
            if fallback_note in members:
                notes_member = fallback_note

        if notes_member and notes_member in members:
            nroot = _parse_xml_bytes_safe(members[notes_member], notes_member)
            nlines = []
            for p_el in nroot.iter():
                if _local_tag(p_el.tag) == "p":
                    ntxt = _clean_text(
                        "".join(el.text for el in p_el.iter() if _local_tag(el.tag) == "t" and el.text)
                    ).strip()
                    if ntxt and not ntxt.isdigit():
                        nlines.append(ntxt)
            notes_text = "\n".join(nlines).strip()
            if notes_text:
                speaker_notes[idx] = notes_text

        slide_md_lines = [f"## Slide {idx}: {slide_heading}"]
        for b in body_bullets:
            slide_md_lines.append(f"- {b}")
        if notes_text:
            slide_md_lines.append(f"\n> **Speaker Notes:** {notes_text}")
        sec_md = "\n".join(slide_md_lines)
        sections.append({
            "title": slide_heading,
            "kind": "slide",
            "slide_number": idx,
            "content": sec_md,
            "speaker_notes": notes_text,
        })
        md_blocks.append(sec_md)

    md = "\n\n".join(md_blocks)
    title = pres_title or os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format=fmt_name,
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=sections,
        metadata={"slide_count": len(sections), "speaker_notes": speaker_notes},
    )


def _col_ref_to_index(cell_ref: str) -> int:
    m = re.match(r"([A-Za-z]+)", cell_ref or "")
    if not m:
        return 0
    idx = 0
    for ch in m.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def _import_xlsx(abs_path: str) -> ImportedDocument:
    """Pure-stdlib hardened `.xlsx` workbook importer (renders every sheet as a Markdown table)."""
    members = _read_hardened_zip(abs_path)
    _screen_zip_xml_members(members)
    shared_strings: List[str] = []
    if "xl/sharedStrings.xml" in members:
        ss_root = _parse_xml_bytes_safe(members["xl/sharedStrings.xml"], "xl/sharedStrings.xml")
        for si in ss_root:
            if _local_tag(si.tag) == "si":
                shared_strings.append(_clean_text("".join(el.text for el in si.iter() if _local_tag(el.tag) == "t" and el.text)))

    sheet_names: List[str] = []
    if "xl/workbook.xml" in members:
        wb_root = _parse_xml_bytes_safe(members["xl/workbook.xml"], "xl/workbook.xml")
        for sh in wb_root.iter():
            if _local_tag(sh.tag) == "sheet":
                nm = sh.attrib.get("name")
                if nm:
                    sheet_names.append(_clean_text(nm))

    sheet_keys = sorted(
        (k for k in members if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", k, re.IGNORECASE)),
        key=_natural_num_key,
    )
    if not sheet_keys:
        raise UniversalImportError("Malformed XLSX workbook: no worksheet XML parts found.", error_code="MW-E009")

    sections: List[Dict[str, Any]] = []
    md_blocks: List[str] = []
    for idx, skey in enumerate(sheet_keys):
        sname = sheet_names[idx] if idx < len(sheet_names) else f"Sheet{idx + 1}"
        sroot = _parse_xml_bytes_safe(members[skey], skey)
        rows: List[List[str]] = []
        for row_el in sroot.iter():
            if _local_tag(row_el.tag) != "row":
                continue
            row_map: Dict[int, str] = {}
            max_col = -1
            for c_el in row_el:
                if _local_tag(c_el.tag) != "c":
                    continue
                cref = c_el.attrib.get("r", "")
                ctype = c_el.attrib.get("t", "")
                cidx = _col_ref_to_index(cref) if cref else (max_col + 1)
                if cidx > 200:
                    continue
                val = ""
                if ctype == "inlineStr":
                    val = _clean_text("".join(el.text for el in c_el.iter() if _local_tag(el.tag) == "t" and el.text))
                else:
                    v_el = next((ch for ch in c_el if _local_tag(ch.tag) == "v"), None)
                    raw_v = v_el.text if (v_el is not None and v_el.text is not None) else ""
                    if ctype == "s" and raw_v.isdigit():
                        s_i = int(raw_v)
                        val = shared_strings[s_i] if 0 <= s_i < len(shared_strings) else raw_v
                    elif ctype == "b":
                        val = "TRUE" if raw_v == "1" else "FALSE"
                    else:
                        val = _clean_text(raw_v)
                row_map[cidx] = val
                if cidx > max_col:
                    max_col = cidx
            if max_col >= 0:
                rows.append([row_map.get(i, "") for i in range(max_col + 1)])

        tbl_md = _format_markdown_table(rows)
        sec_md = f"## {sname}\n\n{tbl_md}" if tbl_md else f"## {sname}"
        sections.append({"title": sname, "kind": "sheet", "row_count": len(rows), "content": sec_md})
        md_blocks.append(sec_md)

    md = "\n\n".join(md_blocks)
    title = os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format="xlsx",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=sections,
        metadata={"sheet_names": [s["title"] for s in sections], "sheet_count": len(sections)},
    )


def _import_delimited(abs_path: str, fmt_name: str) -> ImportedDocument:
    with open(abs_path, "rb") as fh:
        text = _decode_text_bytes(fh.read())
    delimiter = "\t" if fmt_name == "tsv" else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    md = _format_markdown_table(rows)
    title = os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format=fmt_name,
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": title, "kind": fmt_name, "row_count": len(rows), "content": md}],
        metadata={"row_count": len(rows), "column_count": max((len(r) for r in rows), default=0)},
    )


def _import_epub(abs_path: str) -> ImportedDocument:
    """Hardened EPUB 2/3 importer following `META-INF/container.xml` -> OPF spine -> XHTML."""
    members = _read_hardened_zip(abs_path)
    _screen_zip_xml_members(members, allow_xhtml_html5_doctype=True)
    if "META-INF/container.xml" not in members:
        raise UniversalImportError("Malformed EPUB: missing `META-INF/container.xml`.", error_code="MW-E009")

    cont_root = _parse_xml_bytes_safe(members["META-INF/container.xml"], "META-INF/container.xml")
    opf_path = ""
    for rf in cont_root.iter():
        if _local_tag(rf.tag) == "rootfile":
            opf_path = str(rf.attrib.get("full-path") or "").replace("\\", "/")
            if opf_path:
                break
    if not opf_path or opf_path not in members:
        raise UniversalImportError(f"Malformed EPUB: OPF manifest {opf_path!r} not found.", error_code="MW-E009")

    opf_root = _parse_xml_bytes_safe(members[opf_path], opf_path)
    opf_dir = posixpath.dirname(opf_path)

    book_title = ""
    creator = ""
    manifest_map: Dict[str, str] = {}
    spine_ids: List[str] = []

    for el in opf_root.iter():
        ltag = _local_tag(el.tag)
        if ltag == "title" and not book_title and el.text:
            book_title = _clean_text(el.text).strip()
        elif ltag == "creator" and not creator and el.text:
            creator = _clean_text(el.text).strip()
        elif ltag == "item":
            item_id = str(el.attrib.get("id") or "")
            href = str(el.attrib.get("href") or "")
            if item_id and href:
                full_href = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                manifest_map[item_id] = full_href
                if full_href in members:
                    _assert_no_xml_xxe(
                        members[full_href],
                        full_href,
                        allow_bare_html5_doctype=full_href.lower().endswith(".xhtml"),
                    )
        elif ltag == "itemref":
            idref = str(el.attrib.get("idref") or "")
            if idref:
                spine_ids.append(idref)

    sections: List[Dict[str, Any]] = []
    md_parts: List[str] = []
    for idref in spine_ids:
        target_member = manifest_map.get(idref)
        if not target_member or target_member not in members:
            continue
        raw_xhtml = _decode_text_bytes(members[target_member])
        ch_title, ch_md = _html_to_markdown_safe(raw_xhtml)
        if ch_md:
            sections.append({"title": ch_title or idref, "kind": "epub_chapter", "content": ch_md})
            md_parts.append(ch_md)

    md = "\n\n".join(md_parts)
    title = book_title or os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format="epub",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=sections,
        metadata={"author": creator, "opf_path": opf_path, "chapter_count": len(sections)},
    )


def _import_html(abs_path: str) -> ImportedDocument:
    with open(abs_path, "rb") as fh:
        raw_html = _decode_text_bytes(fh.read())
    title, md = _html_to_markdown_safe(raw_html)
    title = title or os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format="html",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": title, "kind": "html", "content": md}],
        metadata={"sanitized": True},
    )


def _import_rtf(abs_path: str) -> ImportedDocument:
    from .scrivener_io import rtf_to_markdown

    with open(abs_path, "rb") as fh:
        raw_bytes = fh.read()
    md = _clean_text(rtf_to_markdown(raw_bytes)).strip()
    title = os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format="rtf",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": title, "kind": "rtf", "content": md}],
        metadata={},
    )


def _import_ipynb(abs_path: str) -> ImportedDocument:
    with open(abs_path, "rb") as fh:
        raw_text = _decode_text_bytes(fh.read())
    try:
        nb = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise UniversalImportError(f"Invalid Jupyter notebook JSON: {exc}", error_code="MW-E009") from exc
    if not isinstance(nb, dict) or not isinstance(nb.get("cells"), list):
        raise UniversalImportError("Invalid Jupyter notebook schema: missing 'cells' list.", error_code="MW-E009")

    meta = nb.get("metadata") if isinstance(nb.get("metadata"), dict) else {}
    lang_info = meta.get("language_info") if isinstance(meta.get("language_info"), dict) else {}
    lang = re.sub(r"[^a-zA-Z0-9_+-]", "", str(lang_info.get("name") or "python")) or "python"

    sections: List[Dict[str, Any]] = []
    md_parts: List[str] = []
    for idx, cell in enumerate(nb["cells"], start=1):
        if not isinstance(cell, dict):
            continue
        ctype = str(cell.get("cell_type") or "markdown")
        src_val = cell.get("source", "")
        src_text = "".join(str(x) for x in src_val) if isinstance(src_val, list) else str(src_val or "")
        src_text = _clean_text(src_text).rstrip()
        if ctype == "code":
            block = f"```{lang}\n{src_text}\n```"
            outputs = cell.get("outputs") if isinstance(cell.get("outputs"), list) else []
            out_lines: List[str] = []
            for out in outputs:
                if not isinstance(out, dict):
                    continue
                if "text" in out:
                    tval = out["text"]
                    out_lines.append("".join(str(x) for x in tval) if isinstance(tval, list) else str(tval))
                elif isinstance(out.get("data"), dict) and "text/plain" in out["data"]:
                    pval = out["data"]["text/plain"]
                    out_lines.append("".join(str(x) for x in pval) if isinstance(pval, list) else str(pval))
            if out_lines:
                out_str = _clean_text("".join(out_lines)).strip()
                if out_str:
                    block += f"\n\n```text\n{out_str}\n```"
            md_parts.append(block)
            sections.append({"title": f"Cell {idx} ({lang})", "kind": "code_cell", "content": block})
        else:
            if src_text:
                md_parts.append(src_text)
                sections.append({"title": f"Cell {idx} ({ctype})", "kind": f"{ctype}_cell", "content": src_text})

    md = "\n\n".join(md_parts)
    title = os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format="ipynb",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=sections,
        metadata={"cell_count": len(sections), "language": lang},
    )


def _parse_bibtex_entries_linear(raw_text: str) -> List[Dict[str, str]]:
    """
    Strictly O(N) brace-balanced BibTeX scanner using a precomputed delimiter stack map.
    Immune to ReDoS / O(N^2) rescanning on unclosed entries such as ``"@article{" * 11000``.
    """
    n = len(raw_text)
    if n == 0:
        return []

    # Single O(N) stack pass to precompute matching '{' -> '}' and '(' -> ')' indices
    brace_match: Dict[int, int] = {}
    paren_match: Dict[int, int] = {}
    brace_stack: List[int] = []
    paren_stack: List[int] = []
    in_quote = False
    i = 0
    while i < n:
        ch = raw_text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == '"' and not brace_stack:
            in_quote = not in_quote
        elif not in_quote:
            if ch == "{":
                brace_stack.append(i)
            elif ch == "}":
                if brace_stack:
                    brace_match[brace_stack.pop()] = i
            elif ch == "(" and not brace_stack:
                paren_stack.append(i)
            elif ch == ")" and not brace_stack:
                if paren_stack:
                    paren_match[paren_stack.pop()] = i
        i += 1

    entries: List[Dict[str, str]] = []
    pos = 0
    while pos < n:
        at_idx = raw_text.find("@", pos)
        if at_idx == -1:
            break
        j = at_idx + 1
        while j < n and raw_text[j].isalpha():
            j += 1
        if j == at_idx + 1:
            pos = at_idx + 1
            continue
        etype = raw_text[at_idx + 1 : j].lower()
        while j < n and raw_text[j].isspace():
            j += 1
        if j >= n or raw_text[j] not in ("{", "("):
            pos = j
            continue
        open_ch = raw_text[j]
        close_idx = brace_match.get(j) if open_ch == "{" else paren_match.get(j)
        if close_idx is None:
            # Unclosed entry: skip past opener in O(1) without rescanning to EOF
            pos = j + 1
            continue

        inner = raw_text[j + 1 : close_idx]
        pos = close_idx + 1
        if etype in ("comment", "preamble", "string"):
            continue

        comma_idx = inner.find(",")
        if comma_idx == -1:
            continue
        citekey = inner[:comma_idx].strip()
        if not citekey or any(c.isspace() for c in citekey):
            continue

        rec: Dict[str, str] = {"type": etype, "citekey": citekey}
        body = inner[comma_idx + 1 :]
        blen = len(body)
        k = 0
        while k < blen:
            while k < blen and (body[k].isspace() or body[k] == ","):
                k += 1
            if k >= blen:
                break
            k_start = k
            while k < blen and (body[k].isalnum() or body[k] in ("_", "-")):
                k += 1
            fkey = body[k_start:k].lower()
            while k < blen and body[k].isspace():
                k += 1
            if not fkey or k >= blen or body[k] != "=":
                # Advance past unrecognized token safely
                if k == k_start:
                    k += 1
                continue
            k += 1  # skip '='
            while k < blen and body[k].isspace():
                k += 1
            if k >= blen:
                break
            val_parts: List[str] = []
            while k < blen:
                ch_v = body[k]
                if ch_v == "{":
                    depth = 1
                    v_start = k + 1
                    k += 1
                    while k < blen and depth > 0:
                        if body[k] == "\\" and k + 1 < blen:
                            k += 2
                            continue
                        if body[k] == "{":
                            depth += 1
                        elif body[k] == "}":
                            depth -= 1
                        k += 1
                    v_end = k - 1 if depth == 0 else blen
                    val_parts.append(body[v_start:v_end])
                elif ch_v == '"':
                    v_start = k + 1
                    k += 1
                    depth = 0
                    while k < blen:
                        if body[k] == "\\" and k + 1 < blen:
                            k += 2
                            continue
                        if body[k] == "{":
                            depth += 1
                        elif body[k] == "}":
                            depth = max(0, depth - 1)
                        elif body[k] == '"' and depth == 0:
                            break
                        k += 1
                    val_parts.append(body[v_start:k])
                    if k < blen and body[k] == '"':
                        k += 1
                else:
                    v_start = k
                    while k < blen and body[k] not in (",", "#", "\n", "\r"):
                        k += 1
                    val_parts.append(body[v_start:k].strip())
                while k < blen and body[k].isspace():
                    k += 1
                if k < blen and body[k] == "#":
                    k += 1
                    while k < blen and body[k].isspace():
                        k += 1
                    continue
                break
            rec[fkey] = re.sub(r"\s+", " ", "".join(val_parts)).strip()
        entries.append(rec)
    return entries


def _import_bibtex(abs_path: str) -> ImportedDocument:
    with open(abs_path, "rb") as fh:
        raw_text = _decode_text_bytes(fh.read()).lstrip("\ufeff")

    entries = _parse_bibtex_entries_linear(raw_text)

    md_lines = ["# References (BibTeX)"]
    for rec in entries:
        author = rec.get("author", "Unknown")
        year = rec.get("year", "n.d.")
        rtitle = rec.get("title", rec["citekey"]).strip("{}")
        md_lines.append(f"- **[@{rec['citekey']}]** {author} ({year}). *{rtitle}*.")
    md = "\n".join(md_lines)
    title = os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format="bibtex",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": e["citekey"], "kind": "bib_entry", "content": e.get("title", "")} for e in entries],
        metadata={"entry_count": len(entries), "entries": entries},
    )


def _import_ris(abs_path: str) -> ImportedDocument:
    with open(abs_path, "rb") as fh:
        raw_text = _decode_text_bytes(fh.read()).lstrip("\ufeff")

    entries: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    for raw_line in raw_text.splitlines():
        line = raw_line.lstrip("\ufeff")
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"type": val, "authors": [], "title": "", "year": "", "journal": "", "doi": ""}
        elif tag == "ER":
            if cur is not None:
                entries.append(cur)
                cur = None
        elif cur is not None:
            if tag in ("AU", "A1"):
                cur["authors"].append(val)
            elif tag in ("TI", "T1") and not cur["title"]:
                cur["title"] = val
            elif tag in ("PY", "Y1") and not cur["year"]:
                cur["year"] = val[:4]
            elif tag in ("JO", "JF", "T2") and not cur["journal"]:
                cur["journal"] = val
            elif tag == "DO" and not cur["doi"]:
                cur["doi"] = val
    if cur is not None:
        entries.append(cur)

    md_lines = ["# References (RIS)"]
    for idx, rec in enumerate(entries, start=1):
        authors = "; ".join(rec["authors"]) if rec["authors"] else "Unknown"
        year = rec["year"] or "n.d."
        rtitle = rec["title"] or f"Reference {idx}"
        md_lines.append(f"- **{idx}.** {authors} ({year}). *{rtitle}*.")
    md = "\n".join(md_lines)
    title = os.path.splitext(os.path.basename(abs_path))[0]
    return ImportedDocument(
        source_path=abs_path,
        detected_format="ris",
        title=title,
        markdown=md,
        plain_text=_markdown_to_plain(md),
        sections=[{"title": e.get("title") or f"RIS-{i}", "kind": "ris_entry", "content": e.get("title", "")} for i, e in enumerate(entries, 1)],
        metadata={"entry_count": len(entries), "entries": entries},
    )


# ---------------------------------------------------------------------------
# Public Format Auto-Detection & Universal Router
# ---------------------------------------------------------------------------


def detect_input_format(path: Union[str, os.PathLike]) -> str:
    """Auto-detect canonical format key from path structure, extension, and magic bytes."""
    abs_path = os.path.abspath(os.fspath(path))
    if not os.path.exists(abs_path):
        raise FileNotFoundError(f"Input path does not exist: {path}")

    low_name = abs_path.lower().rstrip("/\\")
    if os.path.isdir(abs_path):
        if low_name.endswith(".scriv") or any(fn.lower().endswith(".scrivx") for fn in os.listdir(abs_path)):
            return "scrivener"
        for cand in ("main.tex", "manuscript.tex"):
            if os.path.isfile(os.path.join(abs_path, cand)):
                return "latex"
        raise UniversalImportError(
            f"Unsupported directory input (expected `.scriv` bundle or LaTeX folder): {os.path.basename(abs_path)!r}",
            error_code="MW-E009",
        )

    ext = os.path.splitext(low_name)[1]
    ext_map = {
        ".md": "markdown",
        ".markdown": "markdown",
        ".txt": "text",
        ".tex": "latex",
        ".ltx": "latex",
        ".zip": "overleaf_zip",
        ".docx": "docx",
        ".dotx": "dotx",
        ".dot": "dot_legacy",
        ".doc": "doc_legacy",
        ".odt": "odt",
        ".ott": "ott",
        ".scriv": "scrivener",
        ".scrivx": "scrivener",
        ".pptx": "pptx",
        ".potx": "potx",
        ".xlsx": "xlsx",
        ".csv": "csv",
        ".tsv": "tsv",
        ".epub": "epub",
        ".pdf": "pdf",
        ".html": "html",
        ".htm": "html",
        ".rtf": "rtf",
        ".ipynb": "ipynb",
        ".bib": "bibtex",
        ".ris": "ris",
    }
    if ext in ext_map:
        # Handle mislabeled OLE2 .docx/.dotx vs ZIP .dot gracefully via magic bytes
        if ext in (".docx", ".dotx", ".dot", ".doc"):
            with open(abs_path, "rb") as fh:
                head = fh.read(8)
            if head.startswith(_OLE2_MAGIC):
                return "dot_legacy" if ext in (".dot", ".dotx") else "doc_legacy"
            if ext in (".dot", ".doc") and head.startswith(b"PK\x03\x04"):
                return "dotx" if ext == ".dot" else "docx"
        if ext == ".zip":
            try:
                with zipfile.ZipFile(abs_path, "r") as zf:
                    for info in zf.infolist():
                        low_n = info.filename.lower()
                        if (
                            not info.is_dir()
                            and low_n.endswith(".scrivx")
                            and not low_n.startswith("__macosx/")
                            and "/__macosx/" not in low_n
                        ):
                            return "scrivener"
            except (zipfile.BadZipFile, OSError) as exc:
                import logging

                logging.getLogger(__name__).debug("ZIP Scrivener sniff skipped: %s", exc)
        return ext_map[ext]

    raise UniversalImportError(
        f"Unsupported input file extension {ext!r}. Supported: {', '.join(SUPPORTED_INPUT_EXTENSIONS)}",
        error_code="MW-E009",
    )


def import_any_input(path: Union[str, os.PathLike]) -> ImportedDocument:
    """
    Universal 15-format input router: auto-detects and ingests any supported writing,
    publishing, Office, Overleaf, Scrivener, notebook, spreadsheet, or reference file
    into a normalized `ImportedDocument`.
    """
    abs_path = os.path.abspath(os.fspath(path))
    fmt = detect_input_format(abs_path)

    if fmt in ("markdown", "text"):
        with open(abs_path, "rb") as fh:
            text = _decode_text_bytes(fh.read())
        title = os.path.splitext(os.path.basename(abs_path))[0]
        m_h1 = re.search(r"(?m)^#\s+(.+)$", text)
        if m_h1:
            title = m_h1.group(1).strip()
        return ImportedDocument(
            source_path=abs_path,
            detected_format=fmt,
            title=title,
            markdown=text,
            plain_text=_markdown_to_plain(text) if fmt == "markdown" else text,
            sections=[{"title": title, "kind": fmt, "content": text}],
            metadata={"char_count": len(text)},
        )

    if fmt == "latex":
        entry = abs_path
        if os.path.isdir(abs_path):
            entry = os.path.join(abs_path, "main.tex") if os.path.isfile(os.path.join(abs_path, "main.tex")) else os.path.join(abs_path, "manuscript.tex")
        return _import_latex_file(entry)
    if fmt == "overleaf_zip":
        return _import_overleaf_zip(abs_path)
    if fmt in ("docx", "dotx"):
        return _import_ooxml_word(abs_path, fmt)
    if fmt in ("dot_legacy", "doc_legacy"):
        return _import_legacy_ole2_dot(abs_path, os.path.splitext(abs_path.lower())[1] or ".dot")
    if fmt in ("odt", "ott"):
        return _import_odf_text(abs_path, fmt)
    if fmt == "scrivener":
        return _import_scrivener(abs_path)
    if fmt in ("pptx", "potx"):
        return _import_pptx(abs_path, fmt)
    if fmt == "xlsx":
        return _import_xlsx(abs_path)
    if fmt in ("csv", "tsv"):
        return _import_delimited(abs_path, fmt)
    if fmt == "epub":
        return _import_epub(abs_path)
    if fmt == "pdf":
        return _import_pdf(abs_path)
    if fmt == "html":
        return _import_html(abs_path)
    if fmt == "rtf":
        return _import_rtf(abs_path)
    if fmt == "ipynb":
        return _import_ipynb(abs_path)
    if fmt == "bibtex":
        return _import_bibtex(abs_path)
    if fmt == "ris":
        return _import_ris(abs_path)

    raise UniversalImportError(f"Unsupported detected format: {fmt!r}", error_code="MW-E009")


__all__ = [
    "SUPPORTED_INPUT_EXTENSIONS",
    "UniversalImportError",
    "ImportedDocument",
    "detect_input_format",
    "import_any_input",
]
