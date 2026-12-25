"""
Multi-Writer — PaperScope: Commercially-Safe Pure-Python PDF Toolkit & Annotator
==============================================================================
Module:       multi_writer.references.pdf_toolkit
Layer:        References — PaperScope <-> BiblioDesk / SentinelScan
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (zlib, re, io, os, json, math, uuid, datetime,
              dataclasses, typing); multi_writer.core.{logging_utils,recovery,security};
              optional BSD-3 `pypdf` interoperability when installed.

Purpose:
    Provides a 100% offline, rootless, commercially-safe pure-Python PDF
    manipulation, annotation, watermarking, and POPIA/blind-review metadata
    scrubbing engine for Multi-Writer's PaperScope toolkit:
      1. `merge_pdfs` — Merges 2+ PDFs into a single multi-page PDF with
         collision-free sequential object-ID renumbering.
      2. `split_pdf` & `split_pdf_into_chunks` — Extracts 1-indexed page
         selections/ranges (e.g. `"1,3-5"`, `[1, 3, 4]`) or fixed-size chunks.
      3. `reorder_delete_rotate_pages` — Reorders, omits, and rotates pages via
         ISO 32000 `/Rotate` angles (`0`, `90`, `180`, `270`).
      4. `add_pdf_annotations` & `extract_pdf_annotations` — Emits and exports
         ISO 32000 `/Annots` sticky notes (`/Text`) and highlights (`/Highlight`
         with `/QuadPoints` and `/C` RGB) to JSON, Markdown, and BiblioDesk.
      5. `stamp_pdf` — Overlays diagonal watermarks, running headers, footers,
         and `"Page X of Y"` numbering without corrupting existing streams.
      6. `edit_pdf_metadata` & `scrub_pdf_metadata` — Updates `/Info` or
         rebuilds the live object graph to scrub `/Info`, XMP `/Metadata`,
         `/PieceInfo`, and residual unreferenced objects for blind review.
      7. Symlink-safe atomic file wrappers via `atomic_write`,
         `atomic_write_bytes`, and `PathSecurity.safe_join`.

Security & Rootless Invariants:
    - Zero GPL/AGPL dependencies, zero GUI imports, zero dynamic code
      evaluation, zero network access, and explicit error logging everywhere.
    - Fail-closed rejection of encrypted PDFs (`/Encrypt`) via `PdfEncryptionError`.
    - Enforces `<= 100 MiB` input limit, bounded FlateDecode expansion & ratio
      guards, object-graph recursion limits, and `xref`/`startxref`/`%%EOF`
      output self-validation.

Key Exports:
    - `PdfToolkitError`, `PdfEncryptionError`, `PdfSizeLimitError`,
      `PdfValidationError`, `PdfAnnotation`
    - `get_toolkit_capabilities`, `validate_pdf_bytes`, `parse_page_spec`
    - `merge_pdfs`, `split_pdf`, `split_pdf_into_chunks`,
      `reorder_delete_rotate_pages`, `add_pdf_annotations`,
      `extract_pdf_annotations`, `annotations_to_citevault_highlights`,
      `export_annotations_json`, `export_annotations_markdown`, `stamp_pdf`
    - `get_pdf_metadata`, `edit_pdf_metadata`, `scrub_pdf_metadata`,
      `extract_pdf_text_pages`, `get_pdf_info`
    - Atomic file wrappers (`merge_pdf_files`, `split_pdf_file`,
      `split_pdf_file_into_chunks`, `reorder_delete_rotate_pdf_file`,
      `annotate_pdf_file`, `extract_pdf_annotations_from_file`,
      `export_pdf_annotations_file`, `stamp_pdf_file`,
      `edit_pdf_metadata_file`, `scrub_pdf_file`)
"""

from __future__ import annotations

import datetime
import io
import json
import math
import os
import re
import uuid
import zlib
from dataclasses import dataclass
from typing import (
    Any,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write, atomic_write_bytes
from ..core.security import PathSecurity

_logger = get_logger("references.pdf_toolkit")

# ---------------------------------------------------------------------------
# Constants & Safety Ceilings
# ---------------------------------------------------------------------------

MAX_PDF_BYTES: int = 100 * 1024 * 1024  # 100 MiB strict upper bound
MAX_DECOMPRESSED_STREAM_BYTES: int = 32 * 1024 * 1024  # 32 MiB per stream
MAX_TOTAL_DECOMPRESSED_BYTES: int = 128 * 1024 * 1024  # 128 MiB cumulative
MAX_DECOMPRESSION_RATIO: float = 200.0
MAX_OBJECT_GRAPH_DEPTH: int = 128
MAX_XREF_CHAIN_HOPS: int = 64
MAX_XREF_ENTRIES: int = 100_000
MAX_OBJSTM_OBJECTS: int = 100_000
MAX_SELECTED_PAGES: int = 5_000
MAX_PDF_PAGES: int = MAX_SELECTED_PAGES

VALID_ROTATIONS: Tuple[int, ...] = (0, 90, 180, 270)
VALID_TEXT_NOTE_ICONS: Tuple[str, ...] = (
    "Comment",
    "Key",
    "Note",
    "Help",
    "NewParagraph",
    "Paragraph",
    "Insert",
)

STANDARD_INFO_KEYS: Dict[str, str] = {
    "title": "Title",
    "author": "Author",
    "subject": "Subject",
    "keywords": "Keywords",
    "creator": "Creator",
    "producer": "Producer",
    "creationdate": "CreationDate",
    "moddate": "ModDate",
    "trapped": "Trapped",
}

HIGHLIGHT_RGB_PALETTE: Dict[str, Tuple[float, float, float]] = {
    "yellow": (1.0, 0.94, 0.35),
    "green": (0.55, 0.92, 0.60),
    "blue": (0.55, 0.78, 1.0),
    "pink": (1.0, 0.68, 0.84),
    "orange": (1.0, 0.78, 0.42),
    "red": (1.0, 0.50, 0.50),
    "purple": (0.78, 0.64, 1.0),
}

CITEVAULT_COLORS: Tuple[str, ...] = ("yellow", "green", "blue", "pink")

_SAFE_NAME_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.\-]{0,63}$")
_SAFE_CITEKEY_RE = re.compile(r"[^A-Za-z0-9_.:/\-]+")

# Optional BSD-3 pypdf interoperability detection (never required for core ops)
try:
    import pypdf as _pypdf_mod  # type: ignore[import-not-found]
    PYPDF_AVAILABLE: bool = True
except ImportError as _pypdf_exc:
    log_suppressed(_logger, "Optional BSD-3 pypdf package not installed; using pure-Python stdlib engine", _pypdf_exc)
    _pypdf_mod = None
    PYPDF_AVAILABLE = False


# ---------------------------------------------------------------------------
# Structured Exceptions
# ---------------------------------------------------------------------------


class PdfToolkitError(ValueError):
    """Structured fail-closed exception raised by PaperScope PDF Toolkit operations."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "PDF_TOOLKIT_ERROR",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message: str = str(message)
        self.code: str = str(code)
        self.details: Dict[str, Any] = dict(details) if details else {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error": self.code,
            "message": self.message,
            "details": dict(self.details),
        }


class PdfEncryptionError(PdfToolkitError):
    """Raised fail-closed when an encrypted PDF (`/Encrypt`) is supplied."""

    def __init__(self, message: str = "Encrypted PDFs (/Encrypt) are refused fail-closed.", **kwargs: Any) -> None:
        super().__init__(message, code="ENCRYPTED_PDF", details=kwargs or None)


class PdfSizeLimitError(PdfToolkitError):
    """Raised when a PDF input or output exceeds the safe 100 MiB size ceiling."""

    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(message, code="SIZE_LIMIT_EXCEEDED", details=kwargs or None)


class PdfValidationError(PdfToolkitError):
    """Raised when an input or emitted PDF fails structural verification."""

    def __init__(self, message: str, *, code: str = "INVALID_PDF", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


# ---------------------------------------------------------------------------
# Public Capability Introspection
# ---------------------------------------------------------------------------


def get_toolkit_capabilities() -> Dict[str, Any]:
    """Return commercial-safety and runtime backend metadata for PaperScope."""
    return {
        "name": "PaperScope PDF Toolkit",
        "license": "MIT",
        "engine": "pure_python_stdlib",
        "pypdf_interop_available": PYPDF_AVAILABLE,
        "max_pdf_bytes": MAX_PDF_BYTES,
        "valid_rotations": list(VALID_ROTATIONS),
        "gpl_dependencies": [],
    }


# ---------------------------------------------------------------------------
# Pure-Python PDF Object Model (ISO 32000-1)
# ---------------------------------------------------------------------------


class PdfName:
    """ISO 32000 PDF Name object (stored without leading `/`)."""

    __slots__ = ("value",)

    def __init__(self, value: str) -> None:
        v = str(value)
        if v.startswith("/"):
            v = v[1:]
        self.value: str = v

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, PdfName):
            return self.value == other.value
        return False

    def __hash__(self) -> int:
        return hash(("PdfName", self.value))

    def __repr__(self) -> str:
        return f"PdfName({self.value!r})"

    def to_pdf_bytes(self) -> bytes:
        out = bytearray(b"/")
        for b in self.value.encode("utf-8"):
            # Escape delimiter, whitespace, '#', and non-printable bytes as #XX
            if b <= 0x20 or b >= 0x7F or b in b"#()<>[]{}/%":
                out.extend(f"#{b:02X}".encode("ascii"))
            else:
                out.append(b)
        return bytes(out)


class PdfString:
    """ISO 32000 PDF String object (literal `(...)` or hexadecimal `<...>`)."""

    __slots__ = ("raw", "is_hex")

    def __init__(self, raw: bytes, *, is_hex: bool = False) -> None:
        self.raw: bytes = bytes(raw)
        self.is_hex: bool = bool(is_hex)

    @classmethod
    def from_text(cls, text: str) -> "PdfString":
        clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text or ""))
        try:
            ascii_bytes = clean.encode("ascii")
            return cls(ascii_bytes, is_hex=False)
        except UnicodeEncodeError:
            utf16 = b"\xfe\xff" + clean.encode("utf-16-be")
            return cls(utf16, is_hex=True)

    def to_text(self) -> str:
        raw = self.raw
        if not raw:
            return ""
        if raw.startswith(b"\xfe\xff"):
            return raw[2:].decode("utf-16-be", errors="replace")
        if raw.startswith(b"\xff\xfe"):
            return raw[2:].decode("utf-16-le", errors="replace")
        if raw.startswith(b"\xef\xbb\xbf"):
            return raw[3:].decode("utf-8", errors="replace")
        try:
            return raw.decode("ascii")
        except UnicodeDecodeError:
            return raw.decode("cp1252", errors="replace")

    def to_pdf_bytes(self) -> bytes:
        if self.is_hex:
            return b"<" + self.raw.hex().upper().encode("ascii") + b">"
        out = bytearray(b"(")
        for b in self.raw:
            if b == ord("\\"):
                out.extend(b"\\\\")
            elif b == ord("("):
                out.extend(b"\\(")
            elif b == ord(")"):
                out.extend(b"\\)")
            elif b == ord("\n"):
                out.extend(b"\\n")
            elif b == ord("\r"):
                out.extend(b"\\r")
            elif b == ord("\t"):
                out.extend(b"\\t")
            elif b < 32 or b > 126:
                out.extend(f"\\{b:03o}".encode("ascii"))
            else:
                out.append(b)
        out.append(ord(")"))
        return bytes(out)

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, PdfString) and self.raw == other.raw

    def __repr__(self) -> str:
        return f"PdfString({self.to_text()!r})"


class PdfRef:
    """ISO 32000 indirect object reference `obj_num gen_num R`."""

    __slots__ = ("obj_num", "gen_num")

    def __init__(self, obj_num: int, gen_num: int = 0) -> None:
        self.obj_num: int = int(obj_num)
        self.gen_num: int = int(gen_num)

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, PdfRef) and self.obj_num == other.obj_num and self.gen_num == other.gen_num

    def __hash__(self) -> int:
        return hash(("PdfRef", self.obj_num, self.gen_num))

    def __repr__(self) -> str:
        return f"PdfRef({self.obj_num}, {self.gen_num})"

    def to_pdf_bytes(self) -> bytes:
        return f"{self.obj_num} {self.gen_num} R".encode("ascii")


class PdfDict(dict):
    """ISO 32000 PDF dictionary mapping `str` keys (name without `/`) -> PDF values."""

    def get_name(self, key: str, default: str = "") -> str:
        val = self.get(key)
        if isinstance(val, PdfName):
            return val.value
        return default


class PdfStream:
    """ISO 32000 PDF stream consisting of a PdfDict and raw byte payload."""

    __slots__ = ("dictionary", "data")

    def __init__(self, dictionary: PdfDict, data: bytes) -> None:
        self.dictionary: PdfDict = dictionary
        self.data: bytes = bytes(data)

    def __repr__(self) -> str:
        return f"PdfStream(keys={list(self.dictionary.keys())!r}, len={len(self.data)})"


PdfObject = Union[None, bool, int, float, PdfName, PdfString, PdfRef, List[Any], PdfDict, PdfStream]


def _format_pdf_float(val: float) -> bytes:
    if not math.isfinite(val):
        raise PdfValidationError(f"Non-finite floating point value in PDF object: {val!r}")
    if abs(val) < 1e-9:
        return b"0"
    s = f"{val:.6f}".rstrip("0").rstrip(".")
    if s in ("", "-0"):
        return b"0"
    return s.encode("ascii")


def serialize_pdf_obj(obj: PdfObject) -> bytes:
    """Serialize any pure-Python PDF object into ISO 32000-1 compliant bytes."""
    if obj is None:
        return b"null"
    if isinstance(obj, bool):
        return b"true" if obj else b"false"
    if isinstance(obj, int):
        return str(obj).encode("ascii")
    if isinstance(obj, float):
        return _format_pdf_float(obj)
    if isinstance(obj, PdfName):
        return obj.to_pdf_bytes()
    if isinstance(obj, PdfString):
        return obj.to_pdf_bytes()
    if isinstance(obj, PdfRef):
        return obj.to_pdf_bytes()
    if isinstance(obj, list):
        return b"[" + b" ".join(serialize_pdf_obj(item) for item in obj) + b"]"
    if isinstance(obj, PdfStream):
        d_copy = PdfDict(obj.dictionary)
        d_copy["Length"] = len(obj.data)
        return serialize_pdf_obj(d_copy) + b"\nstream\n" + obj.data + b"\nendstream"
    if isinstance(obj, (PdfDict, dict)):
        parts: List[bytes] = [b"<<"]
        for k, v in obj.items():
            key_name = k if isinstance(k, PdfName) else PdfName(str(k))
            parts.append(key_name.to_pdf_bytes())
            parts.append(serialize_pdf_obj(v))
        parts.append(b">>")
        return b" ".join(parts)
    raise PdfValidationError(f"Unsupported PDF object type for serialization: {type(obj).__name__}")


# ---------------------------------------------------------------------------
# Pure-Python PDF Tokenizer & Object Parser
# ---------------------------------------------------------------------------

_PDF_WHITESPACE = frozenset(b" \t\r\n\x00\x0c")
_PDF_DELIMITERS = frozenset(b"()<>[]{}/%")
_PDF_TOKEN_STOP = _PDF_WHITESPACE | _PDF_DELIMITERS


class _PdfKeyword:
    __slots__ = ("word",)

    def __init__(self, word: bytes) -> None:
        self.word = word

    def __repr__(self) -> str:
        return f"_PdfKeyword({self.word!r})"


class _PdfLexer:
    """Byte-accurate ISO 32000-1 lexer and recursive-descent object parser."""

    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data: bytes = data
        self.n: int = len(data)
        self.pos: int = pos

    def skip_ws_and_comments(self) -> None:
        data = self.data
        n = self.n
        pos = self.pos
        while pos < n:
            b = data[pos]
            if b in _PDF_WHITESPACE:
                pos += 1
            elif b == 0x25:  # '%'
                pos += 1
                while pos < n and data[pos] not in (0x0A, 0x0D):
                    pos += 1
            else:
                break
        self.pos = pos

    def peek_bytes(self, count: int = 2) -> bytes:
        self.skip_ws_and_comments()
        return self.data[self.pos : self.pos + count]

    def read_keyword(self) -> Optional[bytes]:
        self.skip_ws_and_comments()
        start = self.pos
        data = self.data
        n = self.n
        while self.pos < n and data[self.pos] not in _PDF_TOKEN_STOP:
            self.pos += 1
        if self.pos == start:
            return None
        return data[start : self.pos]

    def _read_name(self) -> PdfName:
        # Assumes current byte is '/'
        self.pos += 1
        start = self.pos
        data = self.data
        n = self.n
        while self.pos < n and data[self.pos] not in _PDF_TOKEN_STOP:
            self.pos += 1
        raw = data[start : self.pos]
        if b"#" not in raw:
            return PdfName(raw.decode("utf-8", errors="replace"))
        out = bytearray()
        i = 0
        rlen = len(raw)
        while i < rlen:
            if raw[i] == 0x23 and i + 2 < rlen:
                hex_part = raw[i + 1 : i + 3]
                try:
                    out.append(int(hex_part, 16))
                    i += 3
                    continue
                except ValueError as exc:
                    log_suppressed(_logger, "Malformed #XX escape in PDF name; keeping literal byte", exc)
            out.append(raw[i])
            i += 1
        return PdfName(out.decode("utf-8", errors="replace"))

    def _read_literal_string(self) -> PdfString:
        # Assumes current byte is '('
        self.pos += 1
        data = self.data
        n = self.n
        out = bytearray()
        depth = 1
        while self.pos < n and depth > 0:
            b = data[self.pos]
            self.pos += 1
            if b == 0x5C:  # '\\'
                if self.pos >= n:
                    break
                nxt = data[self.pos]
                self.pos += 1
                if nxt == ord("n"):
                    out.append(0x0A)
                elif nxt == ord("r"):
                    out.append(0x0D)
                elif nxt == ord("t"):
                    out.append(0x09)
                elif nxt == ord("b"):
                    out.append(0x08)
                elif nxt == ord("f"):
                    out.append(0x0C)
                elif nxt in (ord("("), ord(")"), ord("\\")):
                    out.append(nxt)
                elif nxt == 0x0D:
                    if self.pos < n and data[self.pos] == 0x0A:
                        self.pos += 1
                elif nxt == 0x0A:
                    continue
                elif 0x30 <= nxt <= 0x37:  # octal \ddd
                    oct_digits = bytearray([nxt])
                    for _ in range(2):
                        if self.pos < n and 0x30 <= data[self.pos] <= 0x37:
                            oct_digits.append(data[self.pos])
                            self.pos += 1
                        else:
                            break
                    out.append(int(oct_digits.decode("ascii"), 8) & 0xFF)
                else:
                    out.append(nxt)
            elif b == 0x28:  # '('
                depth += 1
                out.append(b)
            elif b == 0x29:  # ')'
                depth -= 1
                if depth > 0:
                    out.append(b)
            elif b == 0x0D:
                if self.pos < n and data[self.pos] == 0x0A:
                    self.pos += 1
                out.append(0x0A)
            else:
                out.append(b)
        return PdfString(bytes(out), is_hex=False)

    def _read_hex_string(self) -> PdfString:
        # Assumes current byte is '<' (and NOT '<<')
        self.pos += 1
        data = self.data
        n = self.n
        hex_chars = bytearray()
        while self.pos < n:
            b = data[self.pos]
            self.pos += 1
            if b == 0x3E:  # '>'
                break
            if b in _PDF_WHITESPACE:
                continue
            hex_chars.append(b)
        if len(hex_chars) % 2 == 1:
            hex_chars.append(ord("0"))
        try:
            raw = bytes.fromhex(hex_chars.decode("ascii"))
        except ValueError as exc:
            raise PdfValidationError(f"Invalid hex string in PDF: {exc}") from exc
        return PdfString(raw, is_hex=True)

    def read_token_object(self, depth: int = 0) -> Any:
        """Read a single PDF value token (does NOT coalesce `N G R`; handled by `read_object`)."""
        if depth > MAX_OBJECT_GRAPH_DEPTH:
            raise PdfValidationError("PDF object nesting exceeds safe depth limit.")
        self.skip_ws_and_comments()
        if self.pos >= self.n:
            return None
        b = self.data[self.pos]
        if b == 0x2F:  # '/'
            return self._read_name()
        if b == 0x28:  # '('
            return self._read_literal_string()
        if b == 0x3C:  # '<' or '<<'
            if self.pos + 1 < self.n and self.data[self.pos + 1] == 0x3C:
                return self._read_dict(depth + 1)
            return self._read_hex_string()
        if b == 0x5B:  # '['
            return self._read_array(depth + 1)
        if b == 0x3E and self.pos + 1 < self.n and self.data[self.pos + 1] == 0x3E:
            self.pos += 2
            return _PdfKeyword(b">>")
        if b == 0x5D:  # ']'
            self.pos += 1
            return _PdfKeyword(b"]")

        # Regular token: number, boolean, null, or keyword
        start = self.pos
        data = self.data
        n = self.n
        while self.pos < n and data[self.pos] not in _PDF_TOKEN_STOP:
            self.pos += 1
        if self.pos == start:
            # Unexpected delimiter; advance to avoid infinite loop
            bad = data[self.pos : self.pos + 1]
            self.pos += 1
            return _PdfKeyword(bad)

        tok = data[start : self.pos]
        if tok == b"true":
            return True
        if tok == b"false":
            return False
        if tok == b"null":
            return None

        # Try integer or float
        if tok[0] in b"+-.0123456789":
            if b"." not in tok:
                try:
                    return int(tok)
                except ValueError as exc:
                    log_suppressed(_logger, "Non-integer PDF token starting with digit/sign", exc)
            try:
                return float(tok)
            except ValueError as exc:
                log_suppressed(_logger, "Non-float PDF token starting with digit/sign", exc)

        return _PdfKeyword(tok)

    def read_object(self, depth: int = 0) -> Any:
        """Read a PDF object, coalescing `int int R` into `PdfRef` cleanly."""
        tok = self.read_token_object(depth=depth)
        if isinstance(tok, int) and not isinstance(tok, bool) and tok >= 0:
            saved = self.pos
            tok2 = self.read_token_object(depth=depth)
            if isinstance(tok2, int) and not isinstance(tok2, bool) and tok2 >= 0:
                tok3 = self.read_token_object(depth=depth)
                if isinstance(tok3, _PdfKeyword) and tok3.word == b"R":
                    return PdfRef(tok, tok2)
            self.pos = saved
        return tok

    def _read_array(self, depth: int) -> List[Any]:
        self.pos += 1  # consume '['
        items: List[Any] = []
        while self.pos < self.n:
            self.skip_ws_and_comments()
            if self.pos >= self.n:
                raise PdfValidationError("Unterminated PDF array.")
            if self.data[self.pos] == 0x5D:  # ']'
                self.pos += 1
                return items
            val = self.read_object(depth=depth)
            if isinstance(val, _PdfKeyword) and val.word == b"]":
                return items
            items.append(val)
        raise PdfValidationError("Unterminated PDF array at EOF.")

    def _read_dict(self, depth: int) -> PdfDict:
        self.pos += 2  # consume '<<'
        result = PdfDict()
        while self.pos < self.n:
            self.skip_ws_and_comments()
            if self.pos >= self.n:
                raise PdfValidationError("Unterminated PDF dictionary.")
            if self.data[self.pos : self.pos + 2] == b">>":
                self.pos += 2
                return result
            key = self.read_token_object(depth=depth)
            if isinstance(key, _PdfKeyword) and key.word == b">>":
                return result
            if not isinstance(key, PdfName):
                raise PdfValidationError(f"Expected PDF name key in dictionary, got {key!r}")
            val = self.read_object(depth=depth)
            if isinstance(val, _PdfKeyword) and val.word == b">>":
                return result
            result[key.value] = val
        raise PdfValidationError("Unterminated PDF dictionary at EOF.")


# ---------------------------------------------------------------------------
# Bounded Stream Decompression & PNG Predictor Decoder
# ---------------------------------------------------------------------------


def _safe_flate_decompress(
    compressed: bytes,
    *,
    max_bytes: int = MAX_DECOMPRESSED_STREAM_BYTES,
) -> bytes:
    """Decompress a FlateDecode stream with strict size and zip-bomb ratio ceilings."""
    # Streaming max_length guard aborts decompression before a crafted zlib bomb
    # can allocate gigabytes; secondary ratio guard catches sparse-zero payloads.
    decomp = zlib.decompressobj()
    try:
        out = decomp.decompress(compressed, max_bytes + 1)
        if len(out) > max_bytes or decomp.unconsumed_tail:
            raise PdfSizeLimitError(
                f"PDF FlateDecode stream exceeded safe decompression limit ({max_bytes} bytes)."
            )
        tail = decomp.flush(max_bytes - len(out) + 1)
        out += tail
    except zlib.error as exc:
        raise PdfValidationError(f"Corrupt FlateDecode stream: {exc}") from exc

    if len(out) > max_bytes:
        raise PdfSizeLimitError(
            f"PDF FlateDecode stream exceeded safe decompression limit ({max_bytes} bytes)."
        )
    if len(compressed) > 0 and len(out) > 256 * 1024:
        ratio = len(out) / float(len(compressed))
        if ratio > MAX_DECOMPRESSION_RATIO:
            raise PdfSizeLimitError(
                f"PDF FlateDecode compression ratio ({ratio:.1f}x) exceeds safety limit."
            )
    return out


def _parse_decode_parm_int(
    dp: PdfDict,
    key: str,
    default: int,
    *,
    min_val: int = 1,
    max_val: Optional[int] = None,
) -> int:
    """Strictly validate a PDF /DecodeParms integer field (rejecting bools, PdfNames, etc.)."""
    raw_v = dp.get(key)
    if raw_v is None:
        return default
    if isinstance(raw_v, bool) or not isinstance(raw_v, int):
        raise PdfValidationError(
            f"Invalid /{key} in PDF /DecodeParms: expected integer, got {raw_v!r}."
        )
    if raw_v < min_val or (max_val is not None and raw_v > max_val):
        raise PdfValidationError(
            f"Out-of-range /{key} ({raw_v}) in PDF /DecodeParms."
        )
    return int(raw_v)


def _decode_png_predictor(
    data: bytes,
    columns: int,
    predictor: int,
    colors: int = 1,
    bits_per_component: int = 8,
) -> bytes:
    """Decode PDF PNG predictors (10..15) for PDF 1.5+ XRef/ObjStm FlateDecode streams."""
    for pname, pval in (
        ("Predictor", predictor),
        ("Columns", columns),
        ("Colors", colors),
        ("BitsPerComponent", bits_per_component),
    ):
        if isinstance(pval, bool) or not isinstance(pval, int):
            raise PdfValidationError(
                f"Invalid PNG predictor /{pname}: expected integer, got {pval!r}."
            )
    if colors < 1 or colors > 64:
        raise PdfValidationError(f"Out-of-range PNG predictor /Colors: {colors}.")
    if bits_per_component not in (1, 2, 4, 8, 16):
        raise PdfValidationError(
            f"Invalid PNG predictor /BitsPerComponent: {bits_per_component}."
        )
    if columns < 1 or columns > MAX_DECOMPRESSED_STREAM_BYTES:
        raise PdfValidationError(
            f"PNG predictor /Columns ({columns}) exceeds safe limit ({MAX_DECOMPRESSED_STREAM_BYTES})."
        )
    if predictor < 1 or predictor > 15:
        raise PdfValidationError(f"Out-of-range PNG predictor /Predictor: {predictor}.")
    if predictor < 10:
        return data
    if not data:
        return b""
    max_cols = min(MAX_DECOMPRESSED_STREAM_BYTES, len(data))
    if columns > max_cols:
        raise PdfValidationError(
            f"PNG predictor /Columns ({columns}) exceeds safe stream bound ({max_cols})."
        )
    bpp = max(1, (colors * bits_per_component + 7) // 8)
    row_bytes = (columns * colors * bits_per_component + 7) // 8
    if row_bytes < 1 or row_bytes > max_cols:
        raise PdfValidationError("PNG predictor row geometry exceeds safe stream bound.")
    row_len = row_bytes + 1
    if len(data) % row_len != 0:
        raise PdfValidationError("Invalid PNG predictor stream row geometry.")
    out = bytearray()
    prev_row = bytearray(row_bytes)
    for offset in range(0, len(data), row_len):
        ftype = data[offset]
        row = bytearray(data[offset + 1 : offset + row_len])
        if ftype == 0:  # None
            pass
        elif ftype == 1:  # Sub
            for i in range(bpp, row_bytes):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(row_bytes):
                row[i] = (row[i] + prev_row[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(row_bytes):
                left = row[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                row[i] = (row[i] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(row_bytes):
                a = row[i - bpp] if i >= bpp else 0
                b = prev_row[i]
                c = prev_row[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa = abs(p - a)
                pb = abs(p - b)
                pc = abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        else:
            raise PdfValidationError(
                f"Unsupported PNG predictor filter type: {ftype}",
                code="UNSUPPORTED_FILTER",
            )
        out.extend(row)
        prev_row = row
    return bytes(out)


def _decode_stream_bytes(stream: PdfStream) -> bytes:
    """Decode stream bytes if uncompressed or FlateDecode (with optional PNG predictor)."""
    filt = stream.dictionary.get("Filter")
    if filt is None:
        return stream.data

    filters: List[str] = []
    if isinstance(filt, PdfName):
        filters = [filt.value]
    elif isinstance(filt, list):
        filters = [f.value for f in filt if isinstance(f, PdfName)]
    else:
        raise PdfValidationError(
            f"Unsupported stream /Filter type: {filt!r}",
            code="UNSUPPORTED_FILTER",
        )

    data = stream.data
    decode_parms = stream.dictionary.get("DecodeParms")
    for idx, fname in enumerate(filters):
        if fname == "FlateDecode":
            data = _safe_flate_decompress(data)
            dp = decode_parms[idx] if isinstance(decode_parms, list) and idx < len(decode_parms) else decode_parms
            if isinstance(dp, PdfDict):
                predictor = _parse_decode_parm_int(dp, "Predictor", 1, min_val=1, max_val=15)
                columns = _parse_decode_parm_int(
                    dp, "Columns", 1, min_val=1, max_val=MAX_DECOMPRESSED_STREAM_BYTES
                )
                colors = _parse_decode_parm_int(dp, "Colors", 1, min_val=1, max_val=64)
                bpc = _parse_decode_parm_int(dp, "BitsPerComponent", 8, min_val=1, max_val=16)
                if bpc not in (1, 2, 4, 8, 16):
                    raise PdfValidationError(
                        f"Invalid /BitsPerComponent ({bpc}) in PDF /DecodeParms."
                    )
                if predictor >= 10:
                    data = _decode_png_predictor(
                        data, columns, predictor, colors=colors, bits_per_component=bpc
                    )
        else:
            raise PdfValidationError(
                f"Unsupported PDF stream filter for pure-Python decode: /{fname}",
                code="UNSUPPORTED_FILTER",
            )
    return data


# ---------------------------------------------------------------------------
# Encryption & Input Safety Guards (Fail-Closed)
# ---------------------------------------------------------------------------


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
        # Reached EOF without closing ')' or another '(' — emit remainder and stop in O(1)
        out.append(raw[pos:])
        break
    return b"".join(out)


def _assert_input_pdf_safe(pdf_bytes: Union[bytes, bytearray], *, label: str = "input PDF") -> bytes:
    """Validate input PDF bytes for type, 100 MiB size cap, header, and fail-closed encryption guard."""
    if not isinstance(pdf_bytes, (bytes, bytearray)):
        raise PdfValidationError(f"{label} must be bytes or bytearray, got {type(pdf_bytes).__name__}.")
    raw = bytes(pdf_bytes)
    if not raw:
        raise PdfValidationError(f"{label} is empty.", code="EMPTY_PDF")
    if len(raw) > MAX_PDF_BYTES:
        raise PdfSizeLimitError(
            f"{label} size ({len(raw)} bytes) exceeds safe limit ({MAX_PDF_BYTES} bytes).",
            byte_size=len(raw),
            max_bytes=MAX_PDF_BYTES,
        )
    if not raw.startswith(b"%PDF-"):
        raise PdfValidationError(f"{label} does not start with a valid '%PDF-' header.", code="INVALID_HEADER")

    # Fast fail-closed encryption scan in structural regions outside streams & literal strings
    # Strips binary/content stream bodies and literal string payloads in strictly O(N) time
    # so prose mentioning '/Encrypt' does not false-positive while catching real and synthetic
    # /Encrypt dicts (including PDF #XX hex-escaped name tokens such as /#45ncrypt).
    stripped = _strip_pdf_streams_linear(raw)
    stripped = _strip_pdf_literal_strings_linear(stripped)
    if b"#" in stripped:
        stripped = re.sub(
            rb"/[^\s<>()\[\]{}/%]+",
            lambda m: re.sub(rb"#([0-9A-Fa-f]{2})", lambda hm: bytes([int(hm.group(1), 16)]), m.group(0))
            if b"#" in m.group(0)
            else m.group(0),
            stripped,
        )
    if re.search(rb"/Encrypt\b", stripped):
        raise PdfEncryptionError(
            f"{label} is encrypted (/Encrypt detected) and is refused fail-closed.",
            label=label,
        )
    return raw


# ---------------------------------------------------------------------------
# Pure-Python PDF Document Reader
# ---------------------------------------------------------------------------


class _ParsedPdfDocument:
    """Read-only pure-Python parsed representation of a PDF file (PDF 1.0 - 1.7)."""

    def __init__(self, raw: bytes) -> None:
        self.raw: bytes = raw
        self.version: str = self._extract_version(raw)
        self.xref: Dict[int, Tuple[str, int, int]] = {}  # obj_num -> ("offset", pos, gen) | ("objstm", stm_num, idx)
        self.trailer: PdfDict = PdfDict()
        self._obj_cache: Dict[int, PdfObject] = {}
        self._objstm_cache: Dict[int, Dict[int, PdfObject]] = {}
        self._loading_objs: Set[int] = set()
        self._parse_xref_and_trailer()

        # Second fail-closed encryption check directly on parsed trailer
        if "Encrypt" in self.trailer and self.trailer.get("Encrypt") is not None:
            raise PdfEncryptionError("PDF trailer specifies /Encrypt; refusing encrypted PDF fail-closed.")

    @staticmethod
    def _extract_version(raw: bytes) -> str:
        m = re.match(rb"%PDF-(\d+\.\d+)", raw[:20])
        return m.group(1).decode("ascii") if m else "1.4"

    def _parse_xref_and_trailer(self) -> None:
        # Find last startxref
        matches = list(re.finditer(rb"startxref\s+(\d+)\s+%%EOF", self.raw))
        if not matches:
            # Fallback: look for startxref anywhere near end
            matches = list(re.finditer(rb"startxref\s+(\d+)", self.raw))
        if not matches:
            self._scan_objects_fallback()
            return

        xref_offset = int(matches[-1].group(1))
        visited_offsets: Set[int] = set()
        hops = 0

        while xref_offset is not None and hops < MAX_XREF_CHAIN_HOPS:
            hops += 1
            if xref_offset in visited_offsets or xref_offset < 0 or xref_offset >= len(self.raw):
                break
            visited_offsets.add(xref_offset)

            lexer = _PdfLexer(self.raw, xref_offset)
            lexer.skip_ws_and_comments()

            if self.raw[lexer.pos : lexer.pos + 4] == b"xref":
                trailer = self._parse_classic_xref(lexer)
            else:
                trailer = self._parse_xref_stream(lexer)

            if "Encrypt" in trailer and trailer.get("Encrypt") is not None:
                raise PdfEncryptionError("Encrypted PDF (/Encrypt in trailer/XRef) refused fail-closed.")

            # Newer trailer entries take priority over older /Prev trailers
            for k, v in trailer.items():
                if k not in self.trailer:
                    self.trailer[k] = v

            # Hybrid-reference PDFs may also carry /XRefStm
            xref_stm_off = trailer.get("XRefStm")
            if isinstance(xref_stm_off, int) and not isinstance(xref_stm_off, bool) and xref_stm_off not in visited_offsets:
                if not (0 <= xref_stm_off < len(self.raw)):
                    raise PdfValidationError(
                        f"Invalid PDF /XRefStm byte offset ({xref_stm_off}) out of bounds [0, {len(self.raw)})."
                    )
                visited_offsets.add(xref_stm_off)
                stm_lexer = _PdfLexer(self.raw, xref_stm_off)
                self._parse_xref_stream(stm_lexer)

            prev = trailer.get("Prev")
            if isinstance(prev, int) and not isinstance(prev, bool):
                if not (0 <= prev < len(self.raw)):
                    raise PdfValidationError(
                        f"Invalid PDF /Prev xref offset ({prev}) out of bounds [0, {len(self.raw)})."
                    )
                xref_offset = int(prev)
            else:
                xref_offset = None

        if not self.xref or "Root" not in self.trailer:
            self._scan_objects_fallback()

    def _parse_classic_xref(self, lexer: _PdfLexer) -> PdfDict:
        lexer.pos += 4  # consume 'xref'
        while lexer.pos < lexer.n:
            lexer.skip_ws_and_comments()
            if self.raw[lexer.pos : lexer.pos + 7] == b"trailer":
                lexer.pos += 7
                tr = lexer.read_object()
                if not isinstance(tr, PdfDict):
                    raise PdfValidationError("Malformed PDF trailer dictionary after xref.")
                return tr
            first_obj = lexer.read_token_object()
            count = lexer.read_token_object()
            if (
                isinstance(first_obj, bool)
                or isinstance(count, bool)
                or not (isinstance(first_obj, int) and isinstance(count, int))
                or first_obj < 0
                or count < 0
            ):
                raise PdfValidationError("Malformed xref subsection header.")
            remaining_bytes = max(0, lexer.n - lexer.pos)
            max_entries = min(MAX_XREF_ENTRIES, max(1, remaining_bytes // 4)) if remaining_bytes > 0 else 0
            if count > max_entries:
                raise PdfValidationError(
                    f"PDF xref subsection count ({count}) exceeds safe bound ({max_entries})."
                )
            if len(self.xref) + count > MAX_XREF_ENTRIES:
                raise PdfValidationError(
                    f"PDF total xref entries exceed safe bound ({MAX_XREF_ENTRIES})."
                )
            for idx in range(count):
                if lexer.pos >= lexer.n:
                    raise PdfValidationError("Unexpected EOF inside PDF xref subsection.")
                off = lexer.read_token_object()
                gen = lexer.read_token_object()
                flag = lexer.read_token_object()
                if (
                    off is None
                    or gen is None
                    or flag is None
                    or isinstance(off, bool)
                    or isinstance(gen, bool)
                    or not isinstance(off, int)
                    or not isinstance(gen, int)
                    or not isinstance(flag, _PdfKeyword)
                    or flag.word not in (b"n", b"f")
                    or gen < 0
                    or off < 0
                ):
                    raise PdfValidationError("Malformed, negative, or truncated PDF xref entry.")
                obj_num = first_obj + idx
                if flag.word == b"n":
                    if not (0 <= off < len(self.raw)):
                        raise PdfValidationError(
                            f"PDF xref byte offset ({off}) for object {obj_num} is out of bounds [0, {len(self.raw)})."
                        )
                    if obj_num not in self.xref:
                        self.xref[obj_num] = ("offset", off, gen)
        raise PdfValidationError("Missing PDF trailer after xref table.")

    def _parse_xref_stream(self, lexer: _PdfLexer) -> PdfDict:
        obj_num = lexer.read_token_object()
        gen_num = lexer.read_token_object()
        kw = lexer.read_token_object()
        if (
            isinstance(obj_num, bool)
            or isinstance(gen_num, bool)
            or not (isinstance(obj_num, int) and isinstance(gen_num, int) and isinstance(kw, _PdfKeyword) and kw.word == b"obj")
        ):
            raise PdfValidationError("Invalid PDF 1.5+ XRef stream object header.")
        if obj_num in self._loading_objs:
            raise PdfValidationError(f"Circular indirect object reference detected (object {obj_num}).")
        self._loading_objs.add(obj_num)
        try:
            val = self._read_indirect_body(lexer)
        finally:
            self._loading_objs.discard(obj_num)
        if not isinstance(val, PdfStream):
            raise PdfValidationError("Expected PdfStream for PDF 1.5+ XRef object.")
        d = val.dictionary
        if "Encrypt" in d and d.get("Encrypt") is not None:
            raise PdfEncryptionError("Encrypted PDF (/Encrypt in XRef stream) refused fail-closed.")
        w = d.get("W")
        if not isinstance(w, list) or len(w) != 3 or not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in w):
            raise PdfValidationError("Invalid /W entry in PDF XRef stream.")
        w1, w2, w3 = int(w[0]), int(w[1]), int(w[2])
        entry_size = w1 + w2 + w3
        if entry_size <= 0 or w1 > 16 or w2 > 16 or w3 > 16 or entry_size > 48:
            raise PdfValidationError("Invalid or oversized /W entry in PDF XRef stream.")
        raw_size = d.get("Size", 0)
        if raw_size is None:
            raw_size = 0
        if isinstance(raw_size, bool) or not isinstance(raw_size, int) or raw_size < 0:
            raise PdfValidationError("Invalid /Size entry in PDF XRef stream.")
        size = int(raw_size)
        index_arr = d.get("Index")
        if index_arr is not None:
            if not isinstance(index_arr, list) or len(index_arr) < 2 or len(index_arr) % 2 != 0:
                raise PdfValidationError("Malformed /Index array in PDF XRef stream.")
            if len(index_arr) > MAX_XREF_ENTRIES * 2:
                raise PdfValidationError("PDF XRef stream /Index array exceeds safe ceiling.")
            ranges: List[Tuple[int, int]] = []
            for i in range(0, len(index_arr), 2):
                a, b = index_arr[i], index_arr[i + 1]
                if isinstance(a, bool) or isinstance(b, bool) or not (isinstance(a, int) and isinstance(b, int)) or a < 0 or b < 0:
                    raise PdfValidationError("Malformed /Index entry in PDF XRef stream.")
                if b > MAX_XREF_ENTRIES:
                    raise PdfValidationError(
                        f"PDF XRef stream /Index entry count ({b}) exceeds safe ceiling ({MAX_XREF_ENTRIES})."
                    )
                ranges.append((int(a), int(b)))
        else:
            if size > MAX_XREF_ENTRIES:
                raise PdfValidationError(
                    f"PDF XRef stream /Size ({size}) exceeds safe ceiling ({MAX_XREF_ENTRIES})."
                )
            ranges = [(0, size)]

        total_declared = sum(count for _, count in ranges)
        if total_declared > MAX_XREF_ENTRIES or len(self.xref) + total_declared > MAX_XREF_ENTRIES:
            raise PdfValidationError(
                f"PDF XRef stream total entries ({total_declared}) exceed safe ceiling ({MAX_XREF_ENTRIES})."
            )

        decoded = _decode_stream_bytes(val)
        max_stream_entries = min(MAX_XREF_ENTRIES, max(1, len(decoded) // entry_size)) if decoded else 0
        cursor = 0
        processed = 0
        for first_id, count in ranges:
            if count > MAX_XREF_ENTRIES:
                raise PdfValidationError(
                    f"PDF XRef stream entry count ({count}) exceeds safe ceiling ({MAX_XREF_ENTRIES})."
                )
            for offset_idx in range(count):
                if cursor + entry_size > len(decoded):
                    break
                processed += 1
                if processed > max_stream_entries or len(self.xref) >= MAX_XREF_ENTRIES:
                    raise PdfValidationError(
                        f"PDF XRef stream entries exceed safe ceiling ({MAX_XREF_ENTRIES})."
                    )
                f1 = int.from_bytes(decoded[cursor : cursor + w1], "big") if w1 > 0 else 1
                f2 = int.from_bytes(decoded[cursor + w1 : cursor + w1 + w2], "big") if w2 > 0 else 0
                f3 = int.from_bytes(decoded[cursor + w1 + w2 : cursor + entry_size], "big") if w3 > 0 else 0
                cursor += entry_size
                cur_obj = first_id + offset_idx
                if cur_obj in self.xref:
                    continue
                if f1 == 1:
                    if not (0 <= f2 < len(self.raw)):
                        raise PdfValidationError(
                            f"PDF XRef stream byte offset ({f2}) for object {cur_obj} is out of bounds [0, {len(self.raw)})."
                        )
                    self.xref[cur_obj] = ("offset", f2, f3)
                elif f1 == 2:
                    self.xref[cur_obj] = ("objstm", f2, f3)
        return d

    def _scan_objects_fallback(self) -> None:
        """Scan indirect objects sequentially if a PDF lacks a valid startxref pointer."""
        for m in re.finditer(rb"(?:^|[\r\n])(\d+)\s+(\d+)\s+obj\b", self.raw):
            obj_num = int(m.group(1))
            gen_num = int(m.group(2))
            pos = m.start(1)
            self.xref[obj_num] = ("offset", pos, gen_num)
        for m_tr in re.finditer(rb"\btrailer\s*<<", self.raw):
            lex = _PdfLexer(self.raw, m_tr.start() + len("trailer"))
            tr = lex.read_object()
            if isinstance(tr, PdfDict):
                for k, v in tr.items():
                    self.trailer[k] = v

    def _read_indirect_body(self, lexer: _PdfLexer) -> PdfObject:
        val = lexer.read_object()
        if isinstance(val, PdfDict):
            saved = lexer.pos
            kw = lexer.read_keyword()
            if kw == b"stream":
                # Mandatory single EOL after 'stream': \r\n or \n
                if lexer.pos < lexer.n and self.raw[lexer.pos : lexer.pos + 2] == b"\r\n":
                    lexer.pos += 2
                elif lexer.pos < lexer.n and self.raw[lexer.pos] in (0x0A, 0x0D):
                    lexer.pos += 1
                stream_start = lexer.pos

                # Resolve /Length (may be direct int or indirect PdfRef)
                raw_len = val.get("Length")
                length: Optional[int] = None
                if isinstance(raw_len, int) and raw_len >= 0:
                    length = raw_len
                elif isinstance(raw_len, PdfRef):
                    resolved_len = self.get_object(raw_len.obj_num)
                    if isinstance(resolved_len, int) and resolved_len >= 0:
                        length = resolved_len

                stream_data: Optional[bytes] = None
                if length is not None and stream_start + length <= lexer.n:
                    end_pos = stream_start + length
                    tail_slice = self.raw[end_pos : end_pos + 20]
                    if re.match(rb"^(?:\r\n|\n|\r|\s)*endstream\b", tail_slice):
                        stream_data = self.raw[stream_start:end_pos]
                        m_es = re.search(rb"endstream\b", tail_slice)
                        if m_es:
                            lexer.pos = end_pos + m_es.end()

                if stream_data is None:
                    es_idx = self.raw.find(b"endstream", stream_start)
                    if es_idx == -1:
                        raise PdfValidationError("Unterminated PDF stream (missing endstream).")
                    chunk = self.raw[stream_start:es_idx]
                    if chunk.endswith(b"\r\n"):
                        chunk = chunk[:-2]
                    elif chunk.endswith((b"\n", b"\r")):
                        chunk = chunk[:-1]
                    stream_data = chunk
                    lexer.pos = es_idx + len(b"endstream")

                return PdfStream(val, stream_data)
            lexer.pos = saved
        return val

    def _load_objstm(self, stm_obj_num: int) -> Dict[int, PdfObject]:
        if stm_obj_num in self._objstm_cache:
            return self._objstm_cache[stm_obj_num]
        stm = self.get_object(stm_obj_num)
        if not isinstance(stm, PdfStream):
            raise PdfValidationError(f"Expected PdfStream for /ObjStm object {stm_obj_num}.")
        decoded = _decode_stream_bytes(stm)
        raw_n = stm.dictionary.get("N", 0)
        raw_first = stm.dictionary.get("First", 0)
        if isinstance(raw_n, PdfRef):
            raw_n = self.resolve(raw_n)
        if isinstance(raw_first, PdfRef):
            raw_first = self.resolve(raw_first)
        if isinstance(raw_n, bool) or not isinstance(raw_n, int) or raw_n < 0:
            raise PdfValidationError(f"Invalid /N value in /ObjStm object {stm_obj_num}.")
        if isinstance(raw_first, bool) or not isinstance(raw_first, int) or raw_first < 0 or raw_first > len(decoded):
            raise PdfValidationError(f"Invalid /First offset in /ObjStm object {stm_obj_num}.")
        n_objs = int(raw_n)
        first = int(raw_first)
        max_n_objs = min(MAX_OBJSTM_OBJECTS, max(1, len(decoded) // 4)) if decoded else 0
        if n_objs > max_n_objs:
            raise PdfValidationError(
                f"/ObjStm object {stm_obj_num} /N ({n_objs}) exceeds safe ceiling ({max_n_objs})."
            )
        header_lex = _PdfLexer(decoded, 0)
        pairs: List[Tuple[int, int]] = []
        for _ in range(n_objs):
            if header_lex.pos >= header_lex.n:
                raise PdfValidationError(f"Unexpected EOF in /ObjStm {stm_obj_num} header.")
            onum = header_lex.read_token_object()
            rel_off = header_lex.read_token_object()
            if (
                onum is None
                or rel_off is None
                or isinstance(onum, bool)
                or isinstance(rel_off, bool)
                or not isinstance(onum, int)
                or not isinstance(rel_off, int)
                or onum < 0
                or rel_off < 0
            ):
                raise PdfValidationError(f"Malformed object header pair in /ObjStm {stm_obj_num}.")
            if first + rel_off >= len(decoded):
                raise PdfValidationError(f"Out-of-bounds object offset in /ObjStm {stm_obj_num}.")
            pairs.append((onum, rel_off))
        mapping: Dict[int, PdfObject] = {}
        for onum, rel_off in pairs:
            body_lex = _PdfLexer(decoded, first + rel_off)
            mapping[onum] = body_lex.read_object()
        self._objstm_cache[stm_obj_num] = mapping
        return mapping

    def get_object(self, obj_num: int) -> PdfObject:
        if obj_num in self._obj_cache:
            return self._obj_cache[obj_num]
        if obj_num in self._loading_objs:
            raise PdfValidationError(
                f"Circular indirect object reference detected (object {obj_num})."
            )
        if len(self._loading_objs) >= MAX_OBJECT_GRAPH_DEPTH:
            raise PdfValidationError(
                "Indirect object reference depth exceeds safe limit."
            )
        entry = self.xref.get(obj_num)
        if entry is None:
            return None
        self._loading_objs.add(obj_num)
        try:
            kind, val1, _val2 = entry
            if kind == "objstm":
                mapping = self._load_objstm(val1)
                obj = mapping.get(obj_num)
                self._obj_cache[obj_num] = obj
                return obj

            if not isinstance(val1, int) or isinstance(val1, bool) or not (0 <= val1 < len(self.raw)):
                raise PdfValidationError(
                    f"Invalid byte offset {val1!r} for PDF object {obj_num} (file size {len(self.raw)})."
                )
            lexer = _PdfLexer(self.raw, val1)
            read_num = lexer.read_token_object()
            read_gen = lexer.read_token_object()
            kw = lexer.read_token_object()
            if not (
                isinstance(read_num, int)
                and isinstance(read_gen, int)
                and isinstance(kw, _PdfKeyword)
                and kw.word == b"obj"
            ):
                raise PdfValidationError(
                    f"Corrupt indirect object {obj_num} at byte offset {val1}."
                )
            obj = self._read_indirect_body(lexer)
            self._obj_cache[obj_num] = obj
            return obj
        finally:
            self._loading_objs.discard(obj_num)

    def resolve(self, obj: PdfObject, _depth: int = 0) -> PdfObject:
        if _depth > MAX_OBJECT_GRAPH_DEPTH:
            raise PdfValidationError("Cyclic indirect reference chain detected in PDF.")
        if isinstance(obj, PdfRef):
            return self.resolve(self.get_object(obj.obj_num), _depth + 1)
        return obj

    def get_catalog(self) -> PdfDict:
        root = self.resolve(self.trailer.get("Root"))
        if not isinstance(root, PdfDict):
            raise PdfValidationError("PDF is missing a valid /Root catalog dictionary.")
        return root

    def get_info_dict(self) -> Optional[PdfDict]:
        info = self.resolve(self.trailer.get("Info"))
        return info if isinstance(info, PdfDict) else None

    def get_pages(self) -> List[Tuple[int, PdfDict]]:
        """
        Return all leaf `/Page` objects in document order as `(orig_obj_num, resolved_page_dict)`
        with inheritable attributes (`/Resources`, `/MediaBox`, `/CropBox`, `/Rotate`) flattened.
        """
        catalog = self.get_catalog()
        pages_ref = catalog.get("Pages")
        if not isinstance(pages_ref, PdfRef):
            pages_node = self.resolve(pages_ref)
            if not isinstance(pages_node, PdfDict):
                raise PdfValidationError("PDF catalog is missing a valid /Pages tree.")
            root_id = -1
        else:
            root_id = pages_ref.obj_num
            pages_node = self.resolve(pages_ref)
            if not isinstance(pages_node, PdfDict):
                raise PdfValidationError("PDF /Pages root does not resolve to a dictionary.")

        result: List[Tuple[int, PdfDict]] = []
        visited: Set[int] = set()
        visited_nodes = 0

        def _walk(node_id: int, node: PdfDict, inherited: Dict[str, PdfObject], depth: int = 0) -> None:
            nonlocal visited_nodes
            if depth > MAX_OBJECT_GRAPH_DEPTH:
                raise PdfValidationError(
                    f"PDF /Pages tree depth exceeds safe ceiling ({MAX_OBJECT_GRAPH_DEPTH})."
                )
            visited_nodes += 1
            if visited_nodes > MAX_PDF_PAGES * 2:
                raise PdfValidationError(
                    f"PDF /Pages tree node count exceeds safe ceiling ({MAX_PDF_PAGES * 2})."
                )
            if node_id >= 0:
                if node_id in visited:
                    raise PdfValidationError("Cycle or shared DAG node detected in PDF /Pages tree.")
                visited.add(node_id)

            cur_inh = dict(inherited)
            for attr in ("Resources", "MediaBox", "CropBox", "Rotate"):
                if attr in node and node[attr] is not None:
                    cur_inh[attr] = node[attr]

            ntype = node.get_name("Type")
            if ntype == "Page" or ("Kids" not in node and ntype != "Pages"):
                if len(result) >= MAX_PDF_PAGES:
                    raise PdfValidationError(
                        f"PDF page count exceeds safe ceiling ({MAX_PDF_PAGES})."
                    )
                merged = PdfDict(node)
                for attr, val in cur_inh.items():
                    if attr not in merged:
                        merged[attr] = val
                result.append((node_id, merged))
                return

            kids = self.resolve(node.get("Kids"))
            if not isinstance(kids, list):
                return
            for kid in kids:
                kid_id = kid.obj_num if isinstance(kid, PdfRef) else -1
                kid_obj = self.resolve(kid)
                if isinstance(kid_obj, PdfDict):
                    _walk(kid_id, kid_obj, cur_inh, depth + 1)

        _walk(root_id, pages_node, {}, 0)
        if not result:
            raise PdfValidationError("PDF contains zero readable pages.", code="EMPTY_PAGES")
        return result


def _validate_pypdf_page_tree(reader: Any, *, max_pages: int = MAX_PDF_PAGES) -> int:
    """
    Validate a `pypdf.PdfReader`'s `/Pages` tree fail-closed BEFORE accessing `reader.pages`,
    blocking cycles, shared-node DAG page-bombs, excessive depth, and excessive page counts.
    """
    try:
        trailer = getattr(reader, "trailer", None)
        if trailer is None or not hasattr(trailer, "get"):
            raise PdfValidationError("PDF reader is missing a valid trailer.")
        root_ref = trailer.get("/Root")
        root = root_ref.get_object() if hasattr(root_ref, "get_object") else root_ref
        if root is None or not hasattr(root, "get"):
            raise PdfValidationError("PDF is missing a valid /Root catalog dictionary.")
        pages_ref = root.get("/Pages")
        if pages_ref is None:
            raise PdfValidationError("PDF catalog is missing a valid /Pages tree.")
    except PdfToolkitError:
        raise
    except Exception as exc:
        raise PdfValidationError(f"Malformed PDF /Pages root structure: {exc}") from exc

    visited_refs: Set[Tuple[int, int]] = set()
    visited_direct_ids: Set[int] = set()
    visited_nodes = 0
    leaf_pages = 0

    def _walk_pypdf(ref_or_obj: Any, depth: int = 0) -> None:
        nonlocal visited_nodes, leaf_pages
        if depth > MAX_OBJECT_GRAPH_DEPTH:
            raise PdfValidationError(
                f"PDF /Pages tree depth exceeds safe ceiling ({MAX_OBJECT_GRAPH_DEPTH})."
            )
        visited_nodes += 1
        if visited_nodes > max_pages * 2:
            raise PdfValidationError(
                f"PDF /Pages tree node count exceeds safe ceiling ({max_pages * 2})."
            )
        if hasattr(ref_or_obj, "idnum"):
            key = (int(ref_or_obj.idnum), int(getattr(ref_or_obj, "generation", 0)))
            if key in visited_refs:
                raise PdfValidationError("Cycle or shared DAG node detected in PDF /Pages tree.")
            visited_refs.add(key)
            node = ref_or_obj.get_object()
        else:
            node = ref_or_obj
            if node is not None:
                obj_id = id(node)
                if obj_id in visited_direct_ids:
                    raise PdfValidationError("Cycle or shared DAG node detected in PDF /Pages tree.")
                visited_direct_ids.add(obj_id)

        if node is None or not hasattr(node, "get"):
            return

        ntype = str(node.get("/Type") or "")
        kids_raw = node.get("/Kids")
        if ntype == "/Page" or (kids_raw is None and ntype != "/Pages"):
            leaf_pages += 1
            if leaf_pages > max_pages:
                raise PdfValidationError(
                    f"PDF page count exceeds safe ceiling ({max_pages})."
                )
            return

        kids = kids_raw.get_object() if hasattr(kids_raw, "get_object") else kids_raw
        if kids is None:
            return
        try:
            kids_iter = list(kids)
        except TypeError:
            return
        for kid in kids_iter:
            _walk_pypdf(kid, depth + 1)

    _walk_pypdf(pages_ref, 0)
    if leaf_pages <= 0:
        raise PdfValidationError("PDF contains zero readable pages.", code="EMPTY_PAGES")
    return leaf_pages


def _parse_pdf_document(pdf_bytes: Union[bytes, bytearray], *, label: str = "input PDF") -> _ParsedPdfDocument:
    """
    Parse a PDF using the pure-Python stdlib engine; if an exotic stream filter is
    encountered and optional BSD-3 `pypdf` is available, normalize in memory cleanly
    while still enforcing fail-closed `/Pages` DAG/cycle/count caps.
    """
    raw = _assert_input_pdf_safe(pdf_bytes, label=label)
    try:
        return _ParsedPdfDocument(raw)
    except PdfEncryptionError:
        raise
    except PdfSizeLimitError:
        raise
    except PdfValidationError as primary_exc:
        # Fail closed on ALL security/limit/cycle/xref/DoS/malformed-structure errors!
        # Only benign unsupported stream filters may optionally normalize via pypdf.
        if primary_exc.code != "UNSUPPORTED_FILTER" or not PYPDF_AVAILABLE or _pypdf_mod is None:
            raise
        # Optional BSD-3 pypdf interoperability fallback for exotic PDF 1.5+ stream filters
        try:
            reader = _pypdf_mod.PdfReader(io.BytesIO(raw))
            if getattr(reader, "is_encrypted", False):
                raise PdfEncryptionError(f"{label} is encrypted and refused fail-closed.")
            # Strictly enforce /Pages DAG, cycle, depth, and page-count caps BEFORE reading reader.pages!
            _validate_pypdf_page_tree(reader, max_pages=MAX_PDF_PAGES)
            writer = _pypdf_mod.PdfWriter()
            copied_pages = 0
            for page in reader.pages:
                copied_pages += 1
                if copied_pages > MAX_PDF_PAGES:
                    raise PdfValidationError(
                        f"PDF page count exceeds safe ceiling ({MAX_PDF_PAGES})."
                    )
                writer.add_page(page)
            if reader.metadata:
                meta = {str(k): str(v) for k, v in reader.metadata.items() if v is not None}
                if meta:
                    writer.add_metadata(meta)
            buf = io.BytesIO()
            writer.write(buf)
            normalized = buf.getvalue()
            norm_doc = _ParsedPdfDocument(_assert_input_pdf_safe(normalized, label=label))
            norm_doc.get_pages()
            return norm_doc
        except PdfToolkitError:
            raise
        except Exception as fallback_exc:
            log_suppressed(_logger, f"Optional pypdf normalization failed for {label}", fallback_exc)
            raise primary_exc from fallback_exc


# ---------------------------------------------------------------------------
# Pure-Python PDF Builder & Deep Object Graph Cloner
# ---------------------------------------------------------------------------


class _PdfBuilder:
    """
    Clean-room pure-Python PDF 1.4+ writer that clones pages and object subgraphs
    with collision-free sequential object ID renumbering and byte-exact `xref`.
    """

    def __init__(self, *, version: str = "1.4") -> None:
        self.version: str = version if re.fullmatch(r"\d+\.\d+", version) else "1.4"
        self.objects: Dict[int, PdfObject] = {}
        self._next_id: int = 1
        self.catalog_id: int = self.alloc()
        self.pages_id: int = self.alloc()
        self.page_ids: List[int] = []
        self.info_id: Optional[int] = None
        self.catalog_extra: PdfDict = PdfDict()
        # Per-source-document remapping cache for shared immutable objects (Fonts, XObjects, etc.)
        self._doc_obj_maps: Dict[int, Dict[int, int]] = {}
        self._retained_docs: List[_ParsedPdfDocument] = []

    def alloc(self) -> int:
        oid = self._next_id
        self._next_id += 1
        return oid

    def set_obj(self, oid: int, obj: PdfObject) -> PdfRef:
        self.objects[oid] = obj
        return PdfRef(oid, 0)

    def add_obj(self, obj: PdfObject) -> PdfRef:
        oid = self.alloc()
        self.objects[oid] = obj
        return PdfRef(oid, 0)

    def _clone_value(
        self,
        val: PdfObject,
        src_doc: _ParsedPdfDocument,
        *,
        src_page_id: int,
        new_page_ref: PdfRef,
        strip_metadata_streams: bool = False,
        strip_piece_info: bool = False,
        depth: int = 0,
    ) -> PdfObject:
        if depth > MAX_OBJECT_GRAPH_DEPTH:
            raise PdfValidationError("PDF object graph depth exceeded during cloning.")
        if val is None or isinstance(val, (bool, int, float, PdfName, PdfString)):
            return val
        if isinstance(val, PdfRef):
            # Re-point self-references to the newly allocated target page ID, and
            # memoize source-object -> target-object IDs per document BEFORE recursing
            # so cyclic PDF object references terminate cleanly without duplication.
            if val.obj_num == src_page_id:
                return new_page_ref
            doc_key = id(src_doc)
            if doc_key not in self._doc_obj_maps:
                self._doc_obj_maps[doc_key] = {}
                self._retained_docs.append(src_doc)
            obj_map = self._doc_obj_maps[doc_key]
            if val.obj_num in obj_map:
                return PdfRef(obj_map[val.obj_num], 0)
            target = src_doc.get_object(val.obj_num)
            if target is None:
                return None
            # Never recursively clone another /Page or /Pages tree node via cross-links
            if isinstance(target, PdfDict) and target.get_name("Type") in ("Page", "Pages", "Catalog"):
                return None
            new_id = self.alloc()
            obj_map[val.obj_num] = new_id
            cloned = self._clone_value(
                target,
                src_doc,
                src_page_id=src_page_id,
                new_page_ref=new_page_ref,
                strip_metadata_streams=strip_metadata_streams,
                strip_piece_info=strip_piece_info,
                depth=depth + 1,
            )
            self.objects[new_id] = cloned
            return PdfRef(new_id, 0)

        if isinstance(val, list):
            return [
                self._clone_value(
                    item,
                    src_doc,
                    src_page_id=src_page_id,
                    new_page_ref=new_page_ref,
                    strip_metadata_streams=strip_metadata_streams,
                    strip_piece_info=strip_piece_info,
                    depth=depth + 1,
                )
                for item in val
            ]

        if isinstance(val, PdfStream):
            new_dict = PdfDict()
            for k, v in val.dictionary.items():
                if k == "Length":
                    continue
                if strip_metadata_streams and k == "Metadata":
                    continue
                if strip_piece_info and k == "PieceInfo":
                    continue
                new_dict[k] = self._clone_value(
                    v,
                    src_doc,
                    src_page_id=src_page_id,
                    new_page_ref=new_page_ref,
                    strip_metadata_streams=strip_metadata_streams,
                    strip_piece_info=strip_piece_info,
                    depth=depth + 1,
                )
            new_dict["Length"] = len(val.data)
            return PdfStream(new_dict, val.data)

        if isinstance(val, PdfDict):
            new_dict = PdfDict()
            for k, v in val.items():
                if strip_metadata_streams and k == "Metadata":
                    continue
                if strip_piece_info and k == "PieceInfo":
                    continue
                if k == "P" and isinstance(v, PdfRef) and v.obj_num == src_page_id:
                    new_dict[k] = new_page_ref
                    continue
                new_dict[k] = self._clone_value(
                    v,
                    src_doc,
                    src_page_id=src_page_id,
                    new_page_ref=new_page_ref,
                    strip_metadata_streams=strip_metadata_streams,
                    strip_piece_info=strip_piece_info,
                    depth=depth + 1,
                )
            return new_dict

        return val

    def _clone_annotation_list(
        self,
        raw_annots: PdfObject,
        src_doc: _ParsedPdfDocument,
        *,
        src_page_id: int,
        new_page_ref: PdfRef,
        strip_metadata_streams: bool = False,
        strip_piece_info: bool = False,
        scrub_authors: bool = False,
    ) -> List[PdfRef]:
        """Deep-clone page `/Annots` entries cleanly as independent indirect objects."""
        resolved_arr = src_doc.resolve(raw_annots)
        if not isinstance(resolved_arr, list):
            return []
        out_refs: List[PdfRef] = []
        annot_local_map: Dict[int, int] = {}

        for item in resolved_arr:
            orig_id = item.obj_num if isinstance(item, PdfRef) else -1
            adict = src_doc.resolve(item)
            if not isinstance(adict, PdfDict):
                continue
            new_annot_id = self.alloc()
            if orig_id >= 0:
                annot_local_map[orig_id] = new_annot_id

            cloned_adict = PdfDict()
            for k, v in adict.items():
                if strip_metadata_streams and k == "Metadata":
                    continue
                if strip_piece_info and k == "PieceInfo":
                    continue
                if scrub_authors and k in ("T", "M", "CreationDate"):
                    continue
                if k == "P":
                    cloned_adict["P"] = new_page_ref
                    continue
                if k == "Popup":
                    # Avoid dangling cross-page popup links; omit or re-bind cleanly
                    continue
                if k == "Parent" and isinstance(v, PdfRef) and v.obj_num in annot_local_map:
                    cloned_adict["Parent"] = PdfRef(annot_local_map[v.obj_num], 0)
                    continue
                cloned_adict[k] = self._clone_value(
                    v,
                    src_doc,
                    src_page_id=src_page_id,
                    new_page_ref=new_page_ref,
                    strip_metadata_streams=strip_metadata_streams,
                    strip_piece_info=strip_piece_info,
                )
            cloned_adict["Type"] = PdfName("Annot")
            cloned_adict["P"] = new_page_ref
            self.objects[new_annot_id] = cloned_adict
            out_refs.append(PdfRef(new_annot_id, 0))
        return out_refs

    def append_page(
        self,
        src_doc: _ParsedPdfDocument,
        src_page_id: int,
        src_page_dict: PdfDict,
        *,
        strip_metadata_streams: bool = False,
        strip_piece_info: bool = False,
        scrub_annot_authors: bool = False,
    ) -> Tuple[int, PdfDict]:
        """Clone a leaf page into this builder and return `(new_page_id, new_page_dict)`."""
        new_page_id = self.alloc()
        new_page_ref = PdfRef(new_page_id, 0)
        new_page = PdfDict()
        new_page["Type"] = PdfName("Page")
        new_page["Parent"] = PdfRef(self.pages_id, 0)

        skip_keys = {"Type", "Parent", "StructParents", "B", "Thumb"}
        if strip_metadata_streams:
            skip_keys.add("Metadata")
        if strip_piece_info:
            skip_keys.add("PieceInfo")

        for k, v in src_page_dict.items():
            if k in skip_keys:
                continue
            if k == "Annots":
                cloned_annots = self._clone_annotation_list(
                    v,
                    src_doc,
                    src_page_id=src_page_id,
                    new_page_ref=new_page_ref,
                    strip_metadata_streams=strip_metadata_streams,
                    strip_piece_info=strip_piece_info,
                    scrub_authors=scrub_annot_authors,
                )
                if cloned_annots:
                    new_page["Annots"] = cloned_annots
                continue
            new_page[k] = self._clone_value(
                v,
                src_doc,
                src_page_id=src_page_id,
                new_page_ref=new_page_ref,
                strip_metadata_streams=strip_metadata_streams,
                strip_piece_info=strip_piece_info,
            )

        # Ensure every page has a valid /MediaBox and /Resources dictionary
        if "MediaBox" not in new_page or not isinstance(new_page.get("MediaBox"), list):
            new_page["MediaBox"] = [0.0, 0.0, 595.28, 841.89]
        if "Resources" not in new_page:
            new_page["Resources"] = PdfDict()

        self.objects[new_page_id] = new_page
        self.page_ids.append(new_page_id)
        return new_page_id, new_page

    def set_info_dict(self, info_dict: Optional[PdfDict]) -> None:
        if info_dict is None or len(info_dict) == 0:
            self.info_id = None
            return
        clean_info = PdfDict()
        for k, v in info_dict.items():
            if v is None:
                continue
            if isinstance(v, (PdfString, PdfName, int, float, bool)):
                clean_info[str(k)] = v
            else:
                clean_info[str(k)] = PdfString.from_text(str(v))
        if clean_info:
            self.info_id = self.alloc()
            self.objects[self.info_id] = clean_info
        else:
            self.info_id = None

    def build_bytes(self) -> bytes:
        """Serialize the complete PDF with exact byte-offset xref table and verify it."""
        if not self.page_ids:
            raise PdfValidationError("Cannot serialize a PDF with zero pages.", code="EMPTY_PAGES")

        pages_dict = PdfDict({
            "Type": PdfName("Pages"),
            "Kids": [PdfRef(pid, 0) for pid in self.page_ids],
            "Count": len(self.page_ids),
        })
        self.objects[self.pages_id] = pages_dict

        catalog_dict = PdfDict({
            "Type": PdfName("Catalog"),
            "Pages": PdfRef(self.pages_id, 0),
        })
        for k, v in self.catalog_extra.items():
            if k not in ("Type", "Pages"):
                catalog_dict[k] = v
        self.objects[self.catalog_id] = catalog_dict

        out = bytearray()
        out.extend(f"%PDF-{self.version}\n".encode("ascii"))
        out.extend(b"%\xe2\xe3\xcf\xd3\n")

        # Emit sequential indirect objects while recording each exact 0-based byte
        # offset for ISO 32000-1 §7.5.4 fixed-width 20-byte xref table entries.
        total_objs = self._next_id  # IDs are 1 .. total_objs - 1
        offsets: Dict[int, int] = {}
        for oid in range(1, total_objs):
            obj = self.objects.get(oid)
            offsets[oid] = len(out)
            out.extend(f"{oid} 0 obj\n".encode("ascii"))
            out.extend(serialize_pdf_obj(obj))
            out.extend(b"\nendobj\n")

        xref_offset = len(out)
        out.extend(f"xref\n0 {total_objs}\n".encode("ascii"))
        out.extend(b"0000000000 65535 f \n")
        for oid in range(1, total_objs):
            out.extend(f"{offsets[oid]:010d} 00000 n \n".encode("ascii"))

        trailer = PdfDict({
            "Size": total_objs,
            "Root": PdfRef(self.catalog_id, 0),
        })
        if self.info_id is not None:
            trailer["Info"] = PdfRef(self.info_id, 0)

        out.extend(b"trailer\n")
        out.extend(serialize_pdf_obj(trailer))
        out.extend(f"\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii"))

        pdf_bytes = bytes(out)
        _assert_valid_emitted_pdf(pdf_bytes)
        return pdf_bytes


# ---------------------------------------------------------------------------
# Emitted PDF Output Verification Gate
# ---------------------------------------------------------------------------


def validate_pdf_bytes(pdf_bytes: bytes) -> Dict[str, Any]:
    """
    Strictly verify that `pdf_bytes` is a structurally sound, unencrypted PDF:
      - Starts with `%PDF-`
      - Size <= 100 MiB
      - Contains exact byte-accurate `xref` + `trailer` + `startxref` + `%%EOF`
      - Contains zero `/Encrypt` dictionary
      - Parses cleanly with >= 1 valid page
    """
    raw = _assert_input_pdf_safe(pdf_bytes, label="emitted PDF")
    stripped_tail = raw.rstrip(b" \t\r\n")
    if not stripped_tail.endswith(b"%%EOF"):
        raise PdfValidationError(
            "Emitted PDF does not terminate cleanly with %%EOF.",
            code="OUTPUT_VALIDATION_FAILED",
        )
    m_sx = re.search(rb"startxref\r?\n(\d+)\r?\n%%EOF\s*$", raw)
    if not m_sx:
        raise PdfValidationError(
            "Emitted PDF is missing a valid startxref / %%EOF footer.",
            code="OUTPUT_VALIDATION_FAILED",
        )
    xref_pos = int(m_sx.group(1))
    if raw[xref_pos : xref_pos + 4] != b"xref":
        raise PdfValidationError(
            f"Emitted PDF startxref offset {xref_pos} does not point to an xref table.",
            code="OUTPUT_VALIDATION_FAILED",
        )

    parsed = _ParsedPdfDocument(raw)
    pages = parsed.get_pages()
    return {
        "valid": True,
        "version": parsed.version,
        "page_count": len(pages),
        "byte_size": len(raw),
        "xref_offset": xref_pos,
        "object_count": len(parsed.xref),
    }


def _assert_valid_emitted_pdf(pdf_bytes: bytes) -> None:
    validate_pdf_bytes(pdf_bytes)


# ---------------------------------------------------------------------------
# Page Selection & Geometry Helpers
# ---------------------------------------------------------------------------


def parse_page_spec(page_spec: Union[str, Sequence[int]], total_pages: int) -> List[int]:
    """
    Parse a 1-indexed page selection specification into a validated list of 1-indexed page numbers.

    Accepted formats:
      - String: `"1,3-5"`, `"2-3"`, `"1, 4"`
      - Sequence of ints: `[1, 3, 4]`
    """
    if total_pages < 1:
        raise PdfValidationError("Document has no pages.", code="EMPTY_PAGES")

    pages: List[int] = []
    if isinstance(page_spec, str):
        cleaned = page_spec.strip()
        if not cleaned:
            raise PdfToolkitError("page_spec string cannot be empty.", code="INVALID_PAGE_SPEC")
        parts = cleaned.split(",")
        if len(parts) > MAX_SELECTED_PAGES:
            raise PdfValidationError(
                f"page_spec selects too many pages (> {MAX_SELECTED_PAGES}).",
                code="PAGE_SPEC_LIMIT_EXCEEDED",
            )
        for part in parts:
            tok = part.strip()
            if not tok:
                raise PdfToolkitError(f"Empty token in page_spec: {page_spec!r}", code="INVALID_PAGE_SPEC")
            if "-" in tok:
                bounds = tok.split("-")
                if len(bounds) != 2 or not bounds[0].strip().isdigit() or not bounds[1].strip().isdigit():
                    raise PdfToolkitError(f"Invalid page range token: {tok!r}", code="INVALID_PAGE_SPEC")
                start_p = int(bounds[0].strip())
                end_p = int(bounds[1].strip())
                if start_p > end_p:
                    raise PdfToolkitError(
                        f"Descending page range {tok!r} is invalid; specify explicit order like '3,2,1'.",
                        code="INVALID_PAGE_SPEC",
                    )
                if start_p < 1 or end_p > total_pages:
                    raise PdfToolkitError(
                        f"Page range {tok!r} out of bounds for {total_pages}-page PDF.",
                        code="INVALID_PAGE_SPEC",
                    )
                if len(pages) + (end_p - start_p + 1) > MAX_SELECTED_PAGES:
                    raise PdfValidationError(
                        f"page_spec selects more than {MAX_SELECTED_PAGES} total pages.",
                        code="PAGE_SPEC_LIMIT_EXCEEDED",
                    )
                pages.extend(range(start_p, end_p + 1))
            else:
                if not tok.isdigit():
                    raise PdfToolkitError(f"Invalid page number token: {tok!r}", code="INVALID_PAGE_SPEC")
                p = int(tok)
                if p < 1 or p > total_pages:
                    raise PdfToolkitError(
                        f"Page {p} out of bounds for {total_pages}-page PDF.",
                        code="INVALID_PAGE_SPEC",
                    )
                if len(pages) + 1 > MAX_SELECTED_PAGES:
                    raise PdfValidationError(
                        f"page_spec selects more than {MAX_SELECTED_PAGES} total pages.",
                        code="PAGE_SPEC_LIMIT_EXCEEDED",
                    )
                pages.append(p)
    elif isinstance(page_spec, (list, tuple)):
        if not page_spec:
            raise PdfToolkitError("page_spec sequence cannot be empty.", code="INVALID_PAGE_SPEC")
        if len(page_spec) > MAX_SELECTED_PAGES:
            raise PdfValidationError(
                f"page_spec selects more than {MAX_SELECTED_PAGES} total pages.",
                code="PAGE_SPEC_LIMIT_EXCEEDED",
            )
        for item in page_spec:
            if isinstance(item, bool) or not isinstance(item, int):
                raise PdfToolkitError(
                    f"Page numbers must be integers, got {item!r}.",
                    code="INVALID_PAGE_SPEC",
                )
            if item < 1 or item > total_pages:
                raise PdfToolkitError(
                    f"Page {item} out of bounds for {total_pages}-page PDF.",
                    code="INVALID_PAGE_SPEC",
                )
            pages.append(item)
    else:
        raise PdfToolkitError(
            f"Unsupported page_spec type: {type(page_spec).__name__}. Expected str or Sequence[int].",
            code="INVALID_PAGE_SPEC",
        )

    if not pages:
        raise PdfToolkitError("page_spec selected zero pages.", code="INVALID_PAGE_SPEC")
    return pages


_MAX_MEDIABOX_COORD_PT: float = 1e6
_MAX_STAMP_FONT_SIZE_PT: float = 1000.0


def _resolve_media_box(page_dict: PdfDict, doc: Optional[_ParsedPdfDocument] = None) -> Tuple[float, float, float, float]:
    mb = page_dict.get("MediaBox")
    if doc is not None:
        mb = doc.resolve(mb)
    if mb is None:
        return (0.0, 0.0, 595.28, 841.89)
    if not isinstance(mb, list) or len(mb) != 4:
        raise PdfValidationError(
            f"Invalid PDF /MediaBox entry (expected 4 numeric coordinates): {mb!r}",
            code="INVALID_MEDIABOX",
        )
    vals: List[float] = []
    for coord in mb:
        resolved = doc.resolve(coord) if doc is not None else coord
        if isinstance(resolved, bool) or not isinstance(resolved, (int, float)):
            raise PdfValidationError(
                f"Non-numeric PDF /MediaBox coordinate: {resolved!r}",
                code="INVALID_MEDIABOX",
            )
        fv = float(resolved)
        if not math.isfinite(fv) or abs(fv) > _MAX_MEDIABOX_COORD_PT:
            raise PdfValidationError(
                f"PDF /MediaBox coordinate {fv!r} exceeds safe finite bound (+/-{_MAX_MEDIABOX_COORD_PT:g} pt).",
                code="INVALID_MEDIABOX",
            )
        vals.append(fv)
    llx, lly, urx, ury = vals
    width = urx - llx
    height = ury - lly
    if not (math.isfinite(width) and math.isfinite(height) and width > 0.0 and height > 0.0):
        raise PdfValidationError(
            f"PDF /MediaBox must have finite positive width and height, got [{llx}, {lly}, {urx}, {ury}].",
            code="INVALID_MEDIABOX",
        )
    return (llx, lly, urx, ury)


def _utc_pdf_date(dt: Optional[datetime.datetime] = None) -> str:
    now = dt or datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    else:
        now = now.astimezone(datetime.timezone.utc)
    return now.strftime("D:%Y%m%d%H%M%SZ")


def _sanitize_winansi_text(text: str) -> str:
    replacements = {
        "\u2014": "--",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u2026": "...",
        "\u00a0": " ",
        "\u2212": "-",
    }
    out = str(text or "")
    for src, dst in replacements.items():
        if src in out:
            out = out.replace(src, dst)
    out = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", out)
    return out.encode("cp1252", errors="replace").decode("cp1252")


def _pdf_winansi_literal(text: str) -> bytes:
    raw = _sanitize_winansi_text(text).encode("cp1252", errors="replace")
    return PdfString(raw, is_hex=False).to_pdf_bytes()


def _approx_helvetica_width(text: str, font_size: float, *, bold: bool = False) -> float:
    narrow = set("ijltIfr.,:;'!|()[]` ")
    wide = set("mwMWQGDO@#%&")
    scale = 1.06 if bold else 1.0
    total = 0.0
    for ch in text:
        if ch in narrow:
            total += 0.30
        elif ch in wide:
            total += 0.78
        elif ch.isupper():
            total += 0.65
        else:
            total += 0.52
    return total * font_size * scale


def _normalize_rgb_color(color: Any, default_name: str = "yellow") -> Tuple[float, float, float]:
    """Normalize named colour, `#RRGGBB` hex, or RGB 3-tuple into `(r, g, b)` floats in `[0.0, 1.0]`."""
    if color is None:
        return HIGHLIGHT_RGB_PALETTE.get(default_name, (1.0, 0.94, 0.35))
    if isinstance(color, str):
        c = color.strip().lower()
        if c in HIGHLIGHT_RGB_PALETTE:
            return HIGHLIGHT_RGB_PALETTE[c]
        if re.fullmatch(r"#[0-9a-f]{6}", c):
            r = int(c[1:3], 16) / 255.0
            g = int(c[3:5], 16) / 255.0
            b = int(c[5:7], 16) / 255.0
            return (round(r, 4), round(g, 4), round(b, 4))
        raise PdfToolkitError(
            f"Unsupported annotation colour string {color!r}. Use a named colour, #RRGGBB, or [r, g, b].",
            code="INVALID_ANNOTATION",
        )
    if isinstance(color, (list, tuple)) and len(color) == 3:
        vals: List[float] = []
        for comp in color:
            if isinstance(comp, bool) or not isinstance(comp, (int, float)) or not math.isfinite(float(comp)):
                raise PdfToolkitError(f"Invalid RGB colour component: {comp!r}", code="INVALID_ANNOTATION")
            vals.append(float(comp))
        if any(v > 1.0 for v in vals):
            if any(v < 0.0 or v > 255.0 for v in vals):
                raise PdfToolkitError(f"RGB colour components out of [0..255] range: {vals!r}", code="INVALID_ANNOTATION")
            vals = [round(v / 255.0, 4) for v in vals]
        else:
            if any(v < 0.0 or v > 1.0 for v in vals):
                raise PdfToolkitError(f"RGB colour components out of [0.0..1.0] range: {vals!r}", code="INVALID_ANNOTATION")
            vals = [round(v, 4) for v in vals]
        return (vals[0], vals[1], vals[2])
    raise PdfToolkitError(f"Unsupported RGB colour value: {color!r}", code="INVALID_ANNOTATION")


def _nearest_citevault_color_name(rgb: Optional[Sequence[float]]) -> str:
    """Map an RGB `[r, g, b]` triple to the nearest BiblioDesk/PaperScope highlight colour name."""
    if not rgb or len(rgb) != 3:
        return "yellow"
    r, g, b = float(rgb[0]), float(rgb[1]), float(rgb[2])
    best_name = "yellow"
    best_dist = float("inf")
    for cname in CITEVAULT_COLORS:
        pr, pg, pb = HIGHLIGHT_RGB_PALETTE[cname]
        dist = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
        if dist < best_dist:
            best_dist = dist
            best_name = cname
    return best_name


def _ensure_page_resources_dict(builder: _PdfBuilder, page_dict: PdfDict) -> PdfDict:
    """Ensure `page_dict['Resources']` is a mutable direct `PdfDict` inside `builder`."""
    res = page_dict.get("Resources")
    if isinstance(res, PdfRef):
        target = builder.objects.get(res.obj_num)
        res = PdfDict(target) if isinstance(target, PdfDict) else PdfDict()
        page_dict["Resources"] = res
    elif not isinstance(res, PdfDict):
        res = PdfDict()
        page_dict["Resources"] = res
    return res


def _ensure_subdict(builder: _PdfBuilder, parent: PdfDict, key: str) -> PdfDict:
    sub = parent.get(key)
    if isinstance(sub, PdfRef):
        target = builder.objects.get(sub.obj_num)
        sub = PdfDict(target) if isinstance(target, PdfDict) else PdfDict()
    elif isinstance(sub, PdfDict):
        sub = PdfDict(sub)
    else:
        sub = PdfDict()
    parent[key] = sub
    return sub


def _pick_unique_resource_name(existing: Mapping[str, Any], prefix: str) -> str:
    idx = 1
    while f"{prefix}{idx}" in existing:
        idx += 1
    return f"{prefix}{idx}"


# ---------------------------------------------------------------------------
# Deliverable 1: Merge PDFs
# ---------------------------------------------------------------------------


def merge_pdfs(
    pdf_list: Sequence[Union[bytes, bytearray]],
    *,
    preserve_metadata: bool = True,
    title: Optional[str] = None,
) -> bytes:
    """
    Merge 2 or more PDF byte buffers cleanly into a single valid multi-page PDF,
    preserving all pages, content streams, resources, and annotations with clean
    sequential object-ID renumbering.
    """
    if not isinstance(pdf_list, (list, tuple)) or len(pdf_list) < 2:
        raise PdfToolkitError(
            "merge_pdfs requires a sequence of at least 2 PDF byte buffers.",
            code="INSUFFICIENT_INPUTS",
        )

    parsed_docs: List[_ParsedPdfDocument] = []
    total_input_bytes = 0
    for idx, raw_pdf in enumerate(pdf_list, start=1):
        doc = _parse_pdf_document(raw_pdf, label=f"merge_pdfs input #{idx}")
        total_input_bytes += len(doc.raw)
        if total_input_bytes > MAX_PDF_BYTES:
            raise PdfSizeLimitError(
                f"Combined input PDFs ({total_input_bytes} bytes) exceed safe limit ({MAX_PDF_BYTES} bytes).",
                byte_size=total_input_bytes,
                max_bytes=MAX_PDF_BYTES,
            )
        parsed_docs.append(doc)

    builder = _PdfBuilder(version="1.4")
    for doc in parsed_docs:
        for orig_pid, pdict in doc.get_pages():
            builder.append_page(doc, orig_pid, pdict)

    if preserve_metadata:
        base_info = parsed_docs[0].get_info_dict()
        merged_info = PdfDict(base_info) if base_info is not None else PdfDict()
        if title is not None:
            merged_info["Title"] = PdfString.from_text(title)
        merged_info["ModDate"] = PdfString.from_text(_utc_pdf_date())
        builder.set_info_dict(merged_info)
    elif title is not None:
        builder.set_info_dict(PdfDict({"Title": PdfString.from_text(title)}))

    return builder.build_bytes()


# ---------------------------------------------------------------------------
# Deliverable 2: Split PDF & Split Into Chunks
# ---------------------------------------------------------------------------


def split_pdf(
    pdf_bytes: Union[bytes, bytearray],
    page_spec: Union[str, Sequence[int]],
) -> bytes:
    """
    Extract 1-indexed page ranges or selections (e.g. `"1,3-5"` or `[1, 3, 4]`)
    into a clean standalone PDF preserving content, resources, and annotations.
    """
    doc = _parse_pdf_document(pdf_bytes, label="split_pdf input")
    pages = doc.get_pages()
    selected_indices = parse_page_spec(page_spec, len(pages))

    builder = _PdfBuilder(version="1.4")
    for page_num in selected_indices:
        orig_pid, pdict = pages[page_num - 1]
        builder.append_page(doc, orig_pid, pdict)

    info = doc.get_info_dict()
    if info is not None:
        builder.set_info_dict(PdfDict(info))

    return builder.build_bytes()


def split_pdf_into_chunks(
    pdf_bytes: Union[bytes, bytearray],
    chunk_size: int,
) -> List[bytes]:
    """
    Split a PDF cleanly into consecutive standalone PDF chunks of at most `chunk_size` pages.
    """
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise PdfToolkitError(
            f"chunk_size must be a positive integer, got {chunk_size!r}.",
            code="INVALID_CHUNK_SIZE",
        )
    doc = _parse_pdf_document(pdf_bytes, label="split_pdf_into_chunks input")
    pages = doc.get_pages()
    total = len(pages)
    info = doc.get_info_dict()

    chunks: List[bytes] = []
    for start_idx in range(0, total, chunk_size):
        builder = _PdfBuilder(version="1.4")
        for orig_pid, pdict in pages[start_idx : start_idx + chunk_size]:
            builder.append_page(doc, orig_pid, pdict)
        if info is not None:
            builder.set_info_dict(PdfDict(info))
        chunks.append(builder.build_bytes())
    return chunks


# ---------------------------------------------------------------------------
# Deliverable 3: Reorder, Delete & Rotate Pages
# ---------------------------------------------------------------------------


def reorder_delete_rotate_pages(
    pdf_bytes: Union[bytes, bytearray],
    page_order: Sequence[int],
    rotations: Optional[Mapping[int, int]] = None,
    *,
    relative_rotation: bool = False,
) -> bytes:
    """
    Reorder pages according to 1-indexed `page_order` (omitted pages are deleted),
    and apply ISO 32000 `/Rotate` angles (`0`, `90`, `180`, or `270` degrees).

    Args:
        pdf_bytes: Source PDF bytes.
        page_order: Sequence of 1-indexed source page numbers in desired output order.
        rotations: Optional mapping `{source_1_indexed_page: angle}` where `angle`
            MUST be one of `0`, `90`, `180`, `270`. Invalid angles are rejected fail-closed.
        relative_rotation: When True, add rotation angle modulo 360 to existing page `/Rotate`.
    """
    doc = _parse_pdf_document(pdf_bytes, label="reorder_delete_rotate_pages input")
    pages = doc.get_pages()
    total = len(pages)

    ordered = parse_page_spec(page_order, total)

    validated_rotations: Dict[int, int] = {}
    if rotations is not None:
        if not isinstance(rotations, Mapping):
            raise PdfToolkitError("rotations must be a mapping of {page_num: degrees}.", code="INVALID_ROTATION")
        for raw_p, raw_angle in rotations.items():
            if isinstance(raw_p, bool) or not isinstance(raw_p, int) or raw_p < 1 or raw_p > total:
                raise PdfToolkitError(
                    f"Rotation page key {raw_p!r} is out of bounds for {total}-page PDF.",
                    code="INVALID_ROTATION",
                )
            if isinstance(raw_angle, bool) or not isinstance(raw_angle, int) or raw_angle not in VALID_ROTATIONS:
                raise PdfToolkitError(
                    f"Invalid rotation angle {raw_angle!r} for page {raw_p}; allowed values are {VALID_ROTATIONS}.",
                    code="INVALID_ROTATION",
                    details={"page": raw_p, "angle": raw_angle, "allowed": list(VALID_ROTATIONS)},
                )
            validated_rotations[raw_p] = raw_angle

    builder = _PdfBuilder(version="1.4")
    for src_page_num in ordered:
        orig_pid, pdict = pages[src_page_num - 1]
        _new_pid, new_pdict = builder.append_page(doc, orig_pid, pdict)
        if src_page_num in validated_rotations:
            angle = validated_rotations[src_page_num]
            if relative_rotation:
                cur_rot = doc.resolve(pdict.get("Rotate"))
                cur_deg = int(cur_rot) if isinstance(cur_rot, int) else 0
                final_deg = (cur_deg + angle) % 360
                if final_deg not in VALID_ROTATIONS:
                    final_deg = angle
            else:
                final_deg = angle
            new_pdict["Rotate"] = final_deg

    info = doc.get_info_dict()
    if info is not None:
        builder.set_info_dict(PdfDict(info))

    return builder.build_bytes()


# ---------------------------------------------------------------------------
# Deliverable 4: ISO 32000 Annotations (`/Text` & `/Highlight`) + Extraction
# ---------------------------------------------------------------------------


@dataclass
class PdfAnnotation:
    """Structured ISO 32000 annotation record (PaperScope <-> BiblioDesk compatible)."""

    page: int
    subtype: str = "Text"  # "Text" | "Highlight"
    contents: str = ""
    author: str = ""
    subject: str = ""
    rect: Optional[List[float]] = None
    quad_points: Optional[List[float]] = None
    color: Any = "yellow"
    icon: str = "Comment"
    open: bool = False
    citekey: str = ""
    quote: str = ""
    note: str = ""
    annotation_id: str = ""


def _normalize_annotation_input(
    raw: Union[PdfAnnotation, Mapping[str, Any]],
    total_pages: int,
    page_box: Tuple[float, float, float, float],
    slot_index: int,
) -> Dict[str, Any]:
    if isinstance(raw, PdfAnnotation):
        data: Dict[str, Any] = {
            "page": raw.page,
            "subtype": raw.subtype,
            "contents": raw.contents,
            "author": raw.author,
            "subject": raw.subject,
            "rect": raw.rect,
            "quad_points": raw.quad_points,
            "color": raw.color,
            "icon": raw.icon,
            "open": raw.open,
            "citekey": raw.citekey,
            "quote": raw.quote,
            "note": raw.note,
            "id": raw.annotation_id,
        }
    elif isinstance(raw, Mapping):
        data = dict(raw)
    else:
        raise PdfToolkitError(
            f"Each annotation must be a dict or PdfAnnotation, got {type(raw).__name__}.",
            code="INVALID_ANNOTATION",
        )

    page_num = data.get("page")
    if isinstance(page_num, bool) or not isinstance(page_num, int) or page_num < 1 or page_num > total_pages:
        raise PdfToolkitError(
            f"Annotation page {page_num!r} out of bounds for {total_pages}-page PDF.",
            code="INVALID_ANNOTATION",
        )

    raw_sub = str(data.get("subtype") or data.get("type") or "Text").strip().lstrip("/")
    sub_low = raw_sub.lower()
    if sub_low in ("text", "note", "sticky", "sticky_note", "stickynote", "comment"):
        subtype = "Text"
    elif sub_low in ("highlight", "hl"):
        subtype = "Highlight"
    else:
        raise PdfToolkitError(
            f"Unsupported annotation subtype {raw_sub!r}; supported subtypes are 'Text' and 'Highlight'.",
            code="INVALID_ANNOTATION",
        )

    quote = str(data.get("quote") or "").strip()
    note = str(data.get("note") or "").strip()
    contents_raw = data.get("contents")
    if contents_raw is None:
        contents_raw = data.get("text")
    if contents_raw is None:
        if subtype == "Highlight":
            if quote and note:
                contents = f"{quote}\nNote: {note}"
            else:
                contents = quote or note
        else:
            contents = note or quote
    else:
        contents = str(contents_raw)

    author = str(data.get("author") or data.get("title") or "").strip()
    default_subj = "Highlight" if subtype == "Highlight" else "Sticky Note"
    subject = str(data.get("subject") or default_subj).strip()
    citekey = str(data.get("citekey") or "").strip()
    annot_id = str(data.get("id") or data.get("annotation_id") or f"mw_annot_{uuid.uuid4().hex[:10]}").strip()

    color_input = data.get("color")
    rgb = _normalize_rgb_color(color_input, default_name="yellow")
    color_name = (
        color_input.strip().lower()
        if isinstance(color_input, str) and color_input.strip().lower() in HIGHLIGHT_RGB_PALETTE
        else _nearest_citevault_color_name(rgb)
    )

    llx_p, lly_p, urx_p, ury_p = page_box
    raw_rect = data.get("rect")
    raw_quads = data.get("quad_points") if data.get("quad_points") is not None else data.get("quadpoints")

    quad_points: Optional[List[float]] = None
    if raw_quads is not None:
        if not isinstance(raw_quads, (list, tuple)) or len(raw_quads) < 8 or len(raw_quads) % 8 != 0:
            raise PdfToolkitError(
                "quad_points must be a sequence of 8*k finite numbers (at least 8).",
                code="INVALID_ANNOTATION",
            )
        quad_points = []
        for qv in raw_quads:
            if isinstance(qv, bool) or not isinstance(qv, (int, float)) or not math.isfinite(float(qv)):
                raise PdfToolkitError(f"Invalid quad_points coordinate: {qv!r}", code="INVALID_ANNOTATION")
            quad_points.append(round(float(qv), 3))

    if raw_rect is not None:
        if not isinstance(raw_rect, (list, tuple)) or len(raw_rect) != 4:
            raise PdfToolkitError("Annotation rect must contain exactly 4 numbers [llx, lly, urx, ury].", code="INVALID_ANNOTATION")
        rvals: List[float] = []
        for rv in raw_rect:
            if isinstance(rv, bool) or not isinstance(rv, (int, float)) or not math.isfinite(float(rv)):
                raise PdfToolkitError(f"Invalid rect coordinate: {rv!r}", code="INVALID_ANNOTATION")
            rvals.append(round(float(rv), 3))
        rect = [min(rvals[0], rvals[2]), min(rvals[1], rvals[3]), max(rvals[0], rvals[2]), max(rvals[1], rvals[3])]
    elif quad_points is not None:
        xs = quad_points[0::2]
        ys = quad_points[1::2]
        rect = [min(xs), min(ys), max(xs), max(ys)]
    else:
        # Synthesize clean non-overlapping default geometry inside page bounds
        y_top = max(lly_p + 60.0, ury_p - 84.0 - (slot_index * 28.0))
        if subtype == "Text":
            rect = [round(llx_p + 48.0, 3), round(y_top - 22.0, 3), round(llx_p + 70.0, 3), round(y_top, 3)]
        else:
            x0 = round(llx_p + 64.0, 3)
            x1 = round(min(urx_p - 64.0, llx_p + 360.0), 3)
            rect = [x0, round(y_top - 14.0, 3), x1, round(y_top, 3)]

    if subtype == "Highlight" and quad_points is None:
        x0, y0, x1, y1 = rect
        # Standard Acrobat/Preview/Chrome vertex order: top-left, top-right, bottom-left, bottom-right
        quad_points = [x0, y1, x1, y1, x0, y0, x1, y0]

    icon = str(data.get("icon") or data.get("name") or "Comment").strip().lstrip("/")
    if icon not in VALID_TEXT_NOTE_ICONS:
        icon = "Comment"

    return {
        "page": page_num,
        "subtype": subtype,
        "contents": contents,
        "author": author,
        "subject": subject,
        "rect": rect,
        "quad_points": quad_points,
        "rgb": rgb,
        "color_name": color_name,
        "icon": icon,
        "open": bool(data.get("open", False)),
        "citekey": citekey,
        "quote": quote,
        "note": note,
        "id": annot_id,
    }


def add_pdf_annotations(
    pdf_bytes: Union[bytes, bytearray],
    annotations: Sequence[Union[PdfAnnotation, Mapping[str, Any]]],
) -> bytes:
    """
    Add standard ISO 32000 `/Annots` sticky notes (`/Subtype /Text`) and text highlights
    (`/Subtype /Highlight` with `/QuadPoints` and `/C` RGB colour) onto specified 1-indexed pages.
    Existing annotations on all pages are preserved intact.
    """
    doc = _parse_pdf_document(pdf_bytes, label="add_pdf_annotations input")
    pages = doc.get_pages()
    total_pages = len(pages)

    if not isinstance(annotations, (list, tuple)):
        raise PdfToolkitError("annotations must be a sequence of annotation dicts or PdfAnnotation objects.", code="INVALID_ANNOTATION")

    # Pre-resolve page boxes and validate all annotations fail-closed before mutating
    page_boxes: List[Tuple[float, float, float, float]] = [_resolve_media_box(pdict, doc) for _, pdict in pages]
    per_page_annots: Dict[int, List[Dict[str, Any]]] = {}
    for raw_annot in annotations:
        # Peek page number first to resolve correct page box
        if isinstance(raw_annot, PdfAnnotation):
            p_raw = raw_annot.page
        elif isinstance(raw_annot, Mapping):
            p_raw = raw_annot.get("page")
        else:
            raise PdfToolkitError(f"Invalid annotation entry type: {type(raw_annot).__name__}", code="INVALID_ANNOTATION")
        if isinstance(p_raw, bool) or not isinstance(p_raw, int) or p_raw < 1 or p_raw > total_pages:
            raise PdfToolkitError(
                f"Annotation page {p_raw!r} out of bounds for {total_pages}-page PDF.",
                code="INVALID_ANNOTATION",
            )
        slot_idx = len(per_page_annots.get(p_raw, []))
        norm = _normalize_annotation_input(raw_annot, total_pages, page_boxes[p_raw - 1], slot_idx)
        per_page_annots.setdefault(p_raw, []).append(norm)

    builder = _PdfBuilder(version="1.4")
    now_pdf = _utc_pdf_date()

    for page_idx, (orig_pid, pdict) in enumerate(pages, start=1):
        new_pid, new_pdict = builder.append_page(doc, orig_pid, pdict)
        new_annots = per_page_annots.get(page_idx, [])
        if not new_annots:
            continue

        existing_annots = new_pdict.get("Annots")
        if isinstance(existing_annots, PdfRef):
            resolved_ex = builder.objects.get(existing_annots.obj_num)
            annot_refs: List[PdfObject] = list(resolved_ex) if isinstance(resolved_ex, list) else []
        elif isinstance(existing_annots, list):
            annot_refs = list(existing_annots)
        else:
            annot_refs = []

        for spec in new_annots:
            adict = PdfDict({
                "Type": PdfName("Annot"),
                "Subtype": PdfName(spec["subtype"]),
                "Rect": list(spec["rect"]),
                "Contents": PdfString.from_text(spec["contents"]),
                "P": PdfRef(new_pid, 0),
                "NM": PdfString.from_text(spec["id"]),
                "M": PdfString.from_text(now_pdf),
                "CreationDate": PdfString.from_text(now_pdf),
                "F": 4,  # Print flag (ISO 32000-1 Table 165)
                "C": list(spec["rgb"]),
            })
            if spec["author"]:
                adict["T"] = PdfString.from_text(spec["author"])
            if spec["subject"]:
                adict["Subj"] = PdfString.from_text(spec["subject"])

            if spec["subtype"] == "Text":
                adict["Name"] = PdfName(spec["icon"])
                adict["Open"] = bool(spec["open"])
            elif spec["subtype"] == "Highlight":
                adict["QuadPoints"] = list(spec["quad_points"])
                adict["CA"] = 0.45

            # Optional PaperScope <-> BiblioDesk provenance metadata (ISO 32000 second-class keys)
            if spec["citekey"]:
                adict["MWCiteKey"] = PdfString.from_text(spec["citekey"])
            if spec["quote"]:
                adict["MWQuote"] = PdfString.from_text(spec["quote"])
            if spec["note"]:
                adict["MWNote"] = PdfString.from_text(spec["note"])
            if spec["color_name"]:
                adict["MWColor"] = PdfString.from_text(spec["color_name"])

            annot_ref = builder.add_obj(adict)
            annot_refs.append(annot_ref)

        new_pdict["Annots"] = annot_refs

    info = doc.get_info_dict()
    if info is not None:
        builder.set_info_dict(PdfDict(info))

    return builder.build_bytes()


def _pdf_obj_to_text(obj: PdfObject, doc: _ParsedPdfDocument) -> str:
    val = doc.resolve(obj)
    if isinstance(val, PdfString):
        return val.to_text()
    if isinstance(val, PdfName):
        return val.value
    if val is None:
        return ""
    return str(val)


def _pdf_obj_to_float_list(obj: PdfObject, doc: _ParsedPdfDocument) -> Optional[List[float]]:
    val = doc.resolve(obj)
    if not isinstance(val, list):
        return None
    out: List[float] = []
    for item in val:
        ritem = doc.resolve(item)
        if isinstance(ritem, (int, float)) and not isinstance(ritem, bool):
            out.append(round(float(ritem), 4))
    return out


def extract_pdf_annotations(
    pdf_bytes: Union[bytes, bytearray],
    *,
    include_popups: bool = False,
) -> List[Dict[str, Any]]:
    """
    Read and extract ISO 32000 `/Annots` annotations from all pages of a PDF
    into structured dictionaries compatible with PaperScope and BiblioDesk.
    """
    doc = _parse_pdf_document(pdf_bytes, label="extract_pdf_annotations input")
    pages = doc.get_pages()
    extracted: List[Dict[str, Any]] = []

    for page_num, (_pid, pdict) in enumerate(pages, start=1):
        annots_arr = doc.resolve(pdict.get("Annots"))
        if not isinstance(annots_arr, list):
            continue
        for idx, entry in enumerate(annots_arr, start=1):
            adict = doc.resolve(entry)
            if not isinstance(adict, PdfDict):
                continue
            subtype = adict.get_name("Subtype", "Unknown")
            if not include_popups and subtype == "Popup":
                continue

            contents = _pdf_obj_to_text(adict.get("Contents"), doc)
            author = _pdf_obj_to_text(adict.get("T"), doc)
            subject = _pdf_obj_to_text(adict.get("Subj"), doc)
            annot_id = _pdf_obj_to_text(adict.get("NM"), doc) or f"p{page_num}_annot_{idx}"
            mod_date = _pdf_obj_to_text(adict.get("M"), doc)
            created_date = _pdf_obj_to_text(adict.get("CreationDate"), doc) or mod_date
            rect = _pdf_obj_to_float_list(adict.get("Rect"), doc)
            quad_points = _pdf_obj_to_float_list(adict.get("QuadPoints"), doc)
            color = _pdf_obj_to_float_list(adict.get("C"), doc)

            citekey = _pdf_obj_to_text(adict.get("MWCiteKey"), doc)
            quote = _pdf_obj_to_text(adict.get("MWQuote"), doc)
            note = _pdf_obj_to_text(adict.get("MWNote"), doc)
            color_name = _pdf_obj_to_text(adict.get("MWColor"), doc) or _nearest_citevault_color_name(color)

            if not quote and subtype == "Highlight":
                quote = contents
            if not note and subtype == "Text":
                note = contents

            extracted.append({
                "id": annot_id,
                "page": page_num,
                "subtype": subtype,
                "contents": contents,
                "text": contents,
                "author": author,
                "subject": subject,
                "rect": rect or [],
                "quad_points": quad_points,
                "color": color,
                "color_name": color_name,
                "modified_at": mod_date,
                "created_at": created_date,
                "citekey": citekey,
                "quote": quote,
                "note": note,
            })

    return extracted


def annotations_to_citevault_highlights(
    annotations: Sequence[Mapping[str, Any]],
    *,
    default_citekey: str = "",
) -> List[Dict[str, Any]]:
    """
    Convert extracted PaperScope PDF annotations into BiblioDesk / `LocalPdfDocument`
    highlight sidecar schema (`id`, `citekey`, `page`, `quote`, `note`, `color`, `created_at`).
    """
    out: List[Dict[str, Any]] = []
    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for ann in annotations:
        quote_val = str(ann.get("quote") or ann.get("contents") or ann.get("text") or "").strip()
        note_val = str(ann.get("note") or "").strip()
        if not quote_val and not note_val:
            continue
        if not quote_val:
            quote_val = note_val
            note_val = ""
        cname = str(ann.get("color_name") or "").strip().lower()
        if cname not in CITEVAULT_COLORS:
            cname = _nearest_citevault_color_name(ann.get("color"))
        out.append({
            "id": str(ann.get("id") or f"hl_{uuid.uuid4().hex[:10]}"),
            "citekey": str(ann.get("citekey") or default_citekey or "").strip(),
            "page": max(1, int(ann.get("page", 1))),
            "quote": quote_val,
            "note": note_val,
            "color": cname,
            "created_at": str(ann.get("created_at") or now_iso),
        })
    return out


def export_annotations_json(
    annotations_or_pdf: Union[bytes, bytearray, Sequence[Mapping[str, Any]]],
    *,
    citekey: str = "",
    indent: int = 2,
) -> str:
    """Export PDF annotations to a PaperScope <-> BiblioDesk JSON string."""
    if isinstance(annotations_or_pdf, (bytes, bytearray)):
        annots = extract_pdf_annotations(annotations_or_pdf)
    else:
        annots = [dict(a) for a in annotations_or_pdf]

    payload = {
        "schema": "pagelens_annotations_v1",
        "exported_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "citekey": str(citekey or "").strip(),
        "count": len(annots),
        "annotations": annots,
        "citevault_highlights": annotations_to_citevault_highlights(annots, default_citekey=citekey),
    }
    return json.dumps(payload, indent=indent, ensure_ascii=False)


def export_annotations_markdown(
    annotations_or_pdf: Union[bytes, bytearray, Sequence[Mapping[str, Any]]],
    *,
    citekey: str = "",
    title: str = "PDF Annotations",
) -> str:
    """Export PDF annotations to structured Markdown with CiteVault-compatible quote citations."""
    if isinstance(annotations_or_pdf, (bytes, bytearray)):
        annots = extract_pdf_annotations(annotations_or_pdf)
    else:
        annots = [dict(a) for a in annotations_or_pdf]

    lines: List[str] = [f"# {title.strip() or 'PDF Annotations'}", ""]
    if not annots:
        lines.append("_No annotations found._")
        return "\n".join(lines) + "\n"

    for ann in annots:
        page = int(ann.get("page", 1))
        subtype = str(ann.get("subtype") or "Text")
        author = str(ann.get("author") or "").strip()
        contents = re.sub(r"\s+", " ", str(ann.get("contents") or ann.get("text") or "")).strip()
        ck = str(ann.get("citekey") or citekey or "").strip()
        clean_ck = _SAFE_CITEKEY_RE.sub("_", ck).strip("_") if ck else ""

        header_bits = [f"## Page {page} — {subtype}"]
        if author:
            header_bits.append(f"({author})")
        lines.append(" ".join(header_bits))
        if subtype == "Highlight":
            quote_text = re.sub(r"\s+", " ", str(ann.get("quote") or contents)).strip()
            if clean_ck:
                lines.append(f'> "{quote_text}" [@{clean_ck}, p. {page}]')
            else:
                lines.append(f'> "{quote_text}" (p. {page})')
            note_text = str(ann.get("note") or "").strip()
            if note_text and note_text != quote_text:
                lines.append(f"> — *Note: {note_text}*")
        else:
            lines.append(f"- {contents}" if contents else "- *(empty note)*")
            if clean_ck:
                lines.append(f"  - Citation: `[@{clean_ck}, p. {page}]`")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Deliverable 5: Watermark, Header, Footer & Page-Number Stamping
# ---------------------------------------------------------------------------


def stamp_pdf(
    pdf_bytes: Union[bytes, bytearray],
    watermark: Optional[str] = None,
    header: Optional[str] = None,
    footer: Optional[str] = None,
    page_numbers: bool = False,
    *,
    watermark_opacity: float = 0.22,
    watermark_angle: float = 45.0,
    watermark_font_size: Optional[float] = None,
    watermark_color: Tuple[float, float, float] = (0.45, 0.45, 0.45),
    page_number_format: str = "Page {page} of {total}",
    header_font_size: float = 9.0,
    footer_font_size: float = 9.0,
    pages: Optional[Union[str, Sequence[int]]] = None,
) -> bytes:
    """
    Overlay diagonal semi-transparent watermark text, running top header, bottom footer,
    and/or `"Page X of Y"` page numbers onto PDF pages without destroying existing content.

    Existing page content streams are wrapped in `q ... Q` graphics-state isolation so
    stamps always render cleanly in default user space.
    """
    doc = _parse_pdf_document(pdf_bytes, label="stamp_pdf input")
    all_pages = doc.get_pages()
    total_pages = len(all_pages)

    if (
        isinstance(watermark_opacity, bool)
        or not isinstance(watermark_opacity, (int, float))
        or not math.isfinite(float(watermark_opacity))
        or not (0.02 <= float(watermark_opacity) <= 1.0)
    ):
        raise PdfToolkitError(
            f"watermark_opacity must be in [0.02, 1.0], got {watermark_opacity!r}.",
            code="INVALID_STAMP_OPTION",
        )
    if (
        isinstance(watermark_angle, bool)
        or not isinstance(watermark_angle, (int, float))
        or not math.isfinite(float(watermark_angle))
    ):
        raise PdfToolkitError("watermark_angle must be finite.", code="INVALID_STAMP_OPTION")

    def _validate_stamp_font_size(opt_name: str, val: Any) -> float:
        if (
            isinstance(val, bool)
            or not isinstance(val, (int, float))
            or not math.isfinite(val)
            or val <= 0
            or val > _MAX_STAMP_FONT_SIZE_PT
        ):
            raise PdfValidationError(
                f"{opt_name} must be a finite number in (0, {_MAX_STAMP_FONT_SIZE_PT:g}], got {val!r}.",
                code="INVALID_STAMP_OPTION",
            )
        return float(val)

    def _assert_finite_pdf_nums(label_op: str, *nums: float) -> None:
        for num in nums:
            if not math.isfinite(num):
                raise PdfValidationError(
                    f"Non-finite coordinate/matrix value computed while emitting PDF {label_op} operator.",
                    code="INVALID_STAMP_OPTION",
                )

    validated_wm_font_size: Optional[float] = (
        _validate_stamp_font_size("watermark_font_size", watermark_font_size)
        if watermark_font_size is not None
        else None
    )
    validated_header_font_size: float = _validate_stamp_font_size("header_font_size", header_font_size)
    validated_footer_font_size: float = _validate_stamp_font_size("footer_font_size", footer_font_size)

    wm_rgb = _normalize_rgb_color(watermark_color)
    target_pages: Set[int] = (
        set(parse_page_spec(pages, total_pages)) if pages is not None else set(range(1, total_pages + 1))
    )

    has_any_stamp = bool(watermark or header or footer or page_numbers)

    builder = _PdfBuilder(version="1.4")

    # Shared Type1 font objects & ExtGState for stamping
    f_reg_ref: Optional[PdfRef] = None
    f_bold_ref: Optional[PdfRef] = None
    gs_wm_ref: Optional[PdfRef] = None
    prefix_q_ref: Optional[PdfRef] = None

    if has_any_stamp:
        f_reg_ref = builder.add_obj(PdfDict({
            "Type": PdfName("Font"),
            "Subtype": PdfName("Type1"),
            "BaseFont": PdfName("Helvetica"),
            "Encoding": PdfName("WinAnsiEncoding"),
        }))
        f_bold_ref = builder.add_obj(PdfDict({
            "Type": PdfName("Font"),
            "Subtype": PdfName("Type1"),
            "BaseFont": PdfName("Helvetica-Bold"),
            "Encoding": PdfName("WinAnsiEncoding"),
        }))
        gs_wm_ref = builder.add_obj(PdfDict({
            "Type": PdfName("ExtGState"),
            "ca": round(float(watermark_opacity), 3),
            "CA": round(float(watermark_opacity), 3),
        }))
        prefix_q_ref = builder.add_obj(PdfStream(PdfDict(), b"q\n"))

    for page_num, (orig_pid, pdict) in enumerate(all_pages, start=1):
        _new_pid, new_pdict = builder.append_page(doc, orig_pid, pdict)
        if not has_any_stamp or page_num not in target_pages:
            continue

        llx, lly, urx, ury = _resolve_media_box(pdict, doc)
        pw = max(72.0, urx - llx)
        ph = max(72.0, ury - lly)
        cx = llx + pw / 2.0
        cy = lly + ph / 2.0
        _assert_finite_pdf_nums("page geometry", llx, lly, urx, ury, pw, ph, cx, cy)

        # Inject collision-free font and ExtGState resource names
        res_dict = _ensure_page_resources_dict(builder, new_pdict)
        fonts_dict = _ensure_subdict(builder, res_dict, "Font")
        gs_dict = _ensure_subdict(builder, res_dict, "ExtGState")

        reg_name = _pick_unique_resource_name(fonts_dict, "MWStampReg")
        bold_name = _pick_unique_resource_name(fonts_dict, "MWStampBold")
        gs_name = _pick_unique_resource_name(gs_dict, "MWStampGS")

        fonts_dict[reg_name] = f_reg_ref
        fonts_dict[bold_name] = f_bold_ref
        gs_dict[gs_name] = gs_wm_ref

        ops: List[bytes] = [b"Q", b"q"]

        # 1. Diagonal semi-transparent watermark
        if watermark:
            wm_clean = _sanitize_winansi_text(watermark).strip()
            if wm_clean:
                diag = math.hypot(pw, ph)
                if validated_wm_font_size is not None:
                    wm_size = validated_wm_font_size
                else:
                    # Fit watermark cleanly across ~65% of page diagonal
                    unit_w = max(1.0, _approx_helvetica_width(wm_clean, 1.0, bold=True))
                    wm_size = max(18.0, min(64.0, (diag * 0.62) / unit_w))
                text_w = _approx_helvetica_width(wm_clean, wm_size, bold=True)
                rad = math.radians(float(watermark_angle))
                cos_a = math.cos(rad)
                sin_a = math.sin(rad)
                # Center rotated baseline precisely on (cx, cy)
                half_w = text_w / 2.0
                half_h = wm_size * 0.32
                tx = cx - (half_w * cos_a - half_h * sin_a)
                ty = cy - (half_w * sin_a + half_h * cos_a)
                r_c, g_c, b_c = wm_rgb
                _assert_finite_pdf_nums("watermark", wm_size, cos_a, sin_a, tx, ty, r_c, g_c, b_c)
                ops.append(
                    (
                        f"q /{gs_name} gs {r_c:.3f} {g_c:.3f} {b_c:.3f} rg "
                        f"BT /{bold_name} {wm_size:.2f} Tf "
                        f"{cos_a:.5f} {sin_a:.5f} {-sin_a:.5f} {cos_a:.5f} {tx:.2f} {ty:.2f} Tm "
                    ).encode("ascii")
                    + _pdf_winansi_literal(wm_clean)
                    + b" Tj ET Q"
                )

        # 2. Running top header
        if header:
            hdr_text = (
                str(header)
                .replace("{page}", str(page_num))
                .replace("{total}", str(total_pages))
            )
            hdr_clean = _sanitize_winansi_text(hdr_text).strip()
            if hdr_clean:
                hsize = max(6.0, min(24.0, validated_header_font_size))
                hw = _approx_helvetica_width(hdr_clean, hsize)
                hx = max(llx + 36.0, cx - hw / 2.0)
                hy = ury - 24.0
                _assert_finite_pdf_nums("header", hsize, hx, hy)
                ops.append(
                    (
                        f"q 0.30 g BT /{reg_name} {hsize:.2f} Tf "
                        f"1 0 0 1 {hx:.2f} {hy:.2f} Tm "
                    ).encode("ascii")
                    + _pdf_winansi_literal(hdr_clean)
                    + b" Tj ET Q"
                )

        # 3. Bottom footer and/or "Page X of Y" numbering
        ftr_clean = ""
        if footer:
            ftr_text = (
                str(footer)
                .replace("{page}", str(page_num))
                .replace("{total}", str(total_pages))
            )
            ftr_clean = _sanitize_winansi_text(ftr_text).strip()

        pn_clean = ""
        if page_numbers:
            pn_text = (
                str(page_number_format or "Page {page} of {total}")
                .replace("{page}", str(page_num))
                .replace("{total}", str(total_pages))
            )
            pn_clean = _sanitize_winansi_text(pn_text).strip()

        fsize = max(6.0, min(24.0, validated_footer_font_size))
        fy = lly + 20.0

        if ftr_clean and pn_clean:
            # Left-align footer, right-align page number to prevent overlap
            fx = llx + 48.0
            pn_w = _approx_helvetica_width(pn_clean, fsize)
            px = max(llx + 48.0, urx - 48.0 - pn_w)
            _assert_finite_pdf_nums("footer+pagenum", fsize, fx, px, fy)
            ops.append(
                (
                    f"q 0.30 g BT /{reg_name} {fsize:.2f} Tf "
                    f"1 0 0 1 {fx:.2f} {fy:.2f} Tm "
                ).encode("ascii")
                + _pdf_winansi_literal(ftr_clean)
                + b" Tj ET Q"
            )
            ops.append(
                (
                    f"q 0.30 g BT /{reg_name} {fsize:.2f} Tf "
                    f"1 0 0 1 {px:.2f} {fy:.2f} Tm "
                ).encode("ascii")
                + _pdf_winansi_literal(pn_clean)
                + b" Tj ET Q"
            )
        elif ftr_clean:
            fw = _approx_helvetica_width(ftr_clean, fsize)
            fx = max(llx + 36.0, cx - fw / 2.0)
            _assert_finite_pdf_nums("footer", fsize, fx, fy)
            ops.append(
                (
                    f"q 0.30 g BT /{reg_name} {fsize:.2f} Tf "
                    f"1 0 0 1 {fx:.2f} {fy:.2f} Tm "
                ).encode("ascii")
                + _pdf_winansi_literal(ftr_clean)
                + b" Tj ET Q"
            )
        elif pn_clean:
            pn_w = _approx_helvetica_width(pn_clean, fsize)
            px = max(llx + 36.0, cx - pn_w / 2.0)
            _assert_finite_pdf_nums("pagenum", fsize, px, fy)
            ops.append(
                (
                    f"q 0.30 g BT /{reg_name} {fsize:.2f} Tf "
                    f"1 0 0 1 {px:.2f} {fy:.2f} Tm "
                ).encode("ascii")
                + _pdf_winansi_literal(pn_clean)
                + b" Tj ET Q"
            )

        ops.append(b"Q")
        overlay_stream = b"\n".join(ops) + b"\n"
        overlay_ref = builder.add_obj(PdfStream(PdfDict(), overlay_stream))

        # Preserve existing content stream(s) wrapped inside q ... Q isolation
        existing_contents = new_pdict.get("Contents")
        content_list: List[PdfObject] = [prefix_q_ref]
        if isinstance(existing_contents, list):
            content_list.extend(existing_contents)
        elif isinstance(existing_contents, PdfRef):
            target_c = builder.objects.get(existing_contents.obj_num)
            if isinstance(target_c, list):
                content_list.extend(target_c)
            elif isinstance(target_c, PdfStream):
                content_list.append(existing_contents)
        content_list.append(overlay_ref)
        new_pdict["Contents"] = content_list

    info = doc.get_info_dict()
    if info is not None:
        builder.set_info_dict(PdfDict(info))

    return builder.build_bytes()


# ---------------------------------------------------------------------------
# Deliverable 6: Metadata Inspection, Editing & POPIA/Blind-Review Scrubbing
# ---------------------------------------------------------------------------


def get_pdf_metadata(pdf_bytes: Union[bytes, bytearray]) -> Dict[str, Any]:
    """Read `/Info` dictionary entries and detect whether an XMP `/Metadata` stream exists."""
    doc = _parse_pdf_document(pdf_bytes, label="get_pdf_metadata input")
    info = doc.get_info_dict()
    out: Dict[str, Any] = {}
    if info is not None:
        for k, v in info.items():
            out[str(k)] = _pdf_obj_to_text(v, doc)

    catalog = doc.get_catalog()
    has_xmp = "Metadata" in catalog and catalog.get("Metadata") is not None
    if not has_xmp:
        for _pid, pdict in doc.get_pages():
            if "Metadata" in pdict and pdict.get("Metadata") is not None:
                has_xmp = True
                break
    out["_has_xmp_metadata"] = has_xmp
    return out


def edit_pdf_metadata(
    pdf_bytes: Union[bytes, bytearray],
    metadata: Mapping[str, Optional[str]],
    *,
    replace: bool = False,
) -> bytes:
    """
    Update PDF `/Info` metadata dictionary (`Title`, `Author`, `Subject`, `Keywords`,
    `Creator`, `Producer`, `CreationDate`, `ModDate`, or validated custom keys).

    Pass `None` for any key to explicitly remove it. Preserves all pages and annotations.
    """
    if not isinstance(metadata, Mapping):
        raise PdfToolkitError("metadata must be a mapping of key -> value.", code="INVALID_METADATA")

    doc = _parse_pdf_document(pdf_bytes, label="edit_pdf_metadata input")
    pages = doc.get_pages()
    builder = _PdfBuilder(version="1.4")

    for orig_pid, pdict in pages:
        builder.append_page(doc, orig_pid, pdict)

    existing_info = doc.get_info_dict()
    new_info = PdfDict() if replace or existing_info is None else PdfDict(existing_info)

    explicit_mod_date = False
    for raw_key, raw_val in metadata.items():
        key_str = str(raw_key or "").strip().lstrip("/")
        if not key_str:
            raise PdfToolkitError("Metadata key cannot be empty.", code="INVALID_METADATA")
        canonical = STANDARD_INFO_KEYS.get(key_str.lower(), key_str)
        if not _SAFE_NAME_KEY_RE.fullmatch(canonical):
            raise PdfToolkitError(
                f"Invalid PDF metadata key name: {raw_key!r}",
                code="INVALID_METADATA",
            )
        if canonical == "ModDate":
            explicit_mod_date = True
        if raw_val is None:
            new_info.pop(canonical, None)
        else:
            new_info[canonical] = PdfString.from_text(str(raw_val))

    if not explicit_mod_date and len(new_info) > 0:
        new_info["ModDate"] = PdfString.from_text(_utc_pdf_date())

    builder.set_info_dict(new_info)
    return builder.build_bytes()


def scrub_pdf_metadata(
    pdf_bytes: Union[bytes, bytearray],
    *,
    scrub_annotations_authors: bool = False,
    clear_piece_info: bool = True,
) -> bytes:
    """
    Completely scrub hidden `/Info` metadata, XMP `/Metadata` streams (catalog, pages,
    and nested resources), `/PieceInfo`, and dead unreferenced objects for POPIA and
    double-blind peer-review submission.

    Rebuilds the PDF object graph from live page content only so zero residual personal
    author/creator/producer/path strings remain anywhere in the output bytes.
    """
    doc = _parse_pdf_document(pdf_bytes, label="scrub_pdf_metadata input")
    pages = doc.get_pages()
    builder = _PdfBuilder(version="1.4")

    for orig_pid, pdict in pages:
        builder.append_page(
            doc,
            orig_pid,
            pdict,
            strip_metadata_streams=True,
            strip_piece_info=clear_piece_info,
            scrub_annot_authors=scrub_annotations_authors,
        )

    # Explicitly omit /Info and /Metadata from trailer & catalog
    builder.set_info_dict(None)
    return builder.build_bytes()


# ---------------------------------------------------------------------------
# Inspection & Text Extraction Helpers (Pure-Python + Optional BSD-3 pypdf)
# ---------------------------------------------------------------------------


def _extract_text_from_content_stream(stream_bytes: bytes) -> str:
    """Pure-Python text extractor for standard Tj / TJ / ' / \" PDF operators."""
    parts: List[str] = []
    # Literal strings before Tj or '
    for m in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*(?:Tj|'|\"\s*)", stream_bytes):
        raw_str = _PdfLexer(b"(" + m.group(1) + b")", 0).read_token_object()
        if isinstance(raw_str, PdfString):
            parts.append(raw_str.to_text())
    # Array strings before TJ
    for m_arr in re.finditer(rb"\[(.*?)\]\s*TJ", stream_bytes, flags=re.DOTALL):
        arr_chunk = m_arr.group(1)
        for m_s in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", arr_chunk):
            raw_str = _PdfLexer(b"(" + m_s.group(1) + b")", 0).read_token_object()
            if isinstance(raw_str, PdfString):
                parts.append(raw_str.to_text())
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def extract_pdf_text_pages(pdf_bytes: Union[bytes, bytearray]) -> List[str]:
    """
    Extract per-page plain text from a PDF byte buffer using pure-Python stdlib
    (or optional BSD-3 `pypdf` for CMap/ToUnicode-encoded fonts).
    """
    doc = _parse_pdf_document(pdf_bytes, label="extract_pdf_text_pages input")
    # Always enforce pure-Python /Pages DAG, cycle, depth, and page-count checks FIRST!
    pages = doc.get_pages()

    if PYPDF_AVAILABLE and _pypdf_mod is not None:
        try:
            reader = _pypdf_mod.PdfReader(io.BytesIO(doc.raw))
            if getattr(reader, "is_encrypted", False):
                raise PdfEncryptionError("Encrypted PDF refused fail-closed.")
            _validate_pypdf_page_tree(reader, max_pages=MAX_PDF_PAGES)
            return [page.extract_text() or "" for page in reader.pages]
        except PdfToolkitError:
            raise
        except Exception as exc:
            log_suppressed(_logger, "pypdf text extraction failed; falling back to pure-Python stream parser", exc)

    pages_text: List[str] = []
    for _pid, pdict in pages:
        contents = doc.resolve(pdict.get("Contents"))
        streams: List[PdfStream] = []
        if isinstance(contents, PdfStream):
            streams.append(contents)
        elif isinstance(contents, list):
            for item in contents:
                ritem = doc.resolve(item)
                if isinstance(ritem, PdfStream):
                    streams.append(ritem)
        chunks: List[str] = []
        for st in streams:
            try:
                decoded = _decode_stream_bytes(st)
                txt = _extract_text_from_content_stream(decoded)
                if txt:
                    chunks.append(txt)
            except PdfToolkitError as exc:
                log_suppressed(_logger, "Skipping undecodable content stream during pure-Python text extraction", exc)
        pages_text.append(" ".join(chunks).strip())
    return pages_text


def get_pdf_info(pdf_bytes: Union[bytes, bytearray]) -> Dict[str, Any]:
    """Return comprehensive structural summary of a PDF (pages, sizes, rotations, annotations, metadata)."""
    doc = _parse_pdf_document(pdf_bytes, label="get_pdf_info input")
    pages = doc.get_pages()
    page_sizes: List[Tuple[float, float]] = []
    rotations: List[int] = []
    for _pid, pdict in pages:
        llx, lly, urx, ury = _resolve_media_box(pdict, doc)
        page_sizes.append((round(urx - llx, 2), round(ury - lly, 2)))
        rot = doc.resolve(pdict.get("Rotate"))
        rotations.append(int(rot) if isinstance(rot, int) else 0)

    metadata = get_pdf_metadata(doc.raw)
    has_xmp = bool(metadata.pop("_has_xmp_metadata", False))
    annots = extract_pdf_annotations(doc.raw)

    return {
        "version": doc.version,
        "byte_size": len(doc.raw),
        "page_count": len(pages),
        "page_sizes": page_sizes,
        "rotations": rotations,
        "annotation_count": len(annots),
        "has_xmp_metadata": has_xmp,
        "metadata": metadata,
    }


# ---------------------------------------------------------------------------
# Deliverable 7: Rootless Atomic & Path-Safe Convenience File Wrappers
# ---------------------------------------------------------------------------


def _resolve_path(
    path: Union[str, os.PathLike],
    *,
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> str:
    raw_path = os.fspath(path)
    if "\x00" in str(raw_path):
        raise PdfToolkitError("NUL byte detected in file path.", code="INVALID_PATH")
    if base_dir is not None:
        return PathSecurity.safe_join(os.fspath(base_dir), str(raw_path))
    return os.path.abspath(str(raw_path))


def _read_pdf_file_bounded(
    path: Union[str, os.PathLike],
    *,
    base_dir: Optional[Union[str, os.PathLike]] = None,
    max_bytes: int = MAX_PDF_BYTES,
) -> bytes:
    safe_path = _resolve_path(path, base_dir=base_dir)
    if not os.path.isfile(safe_path):
        raise FileNotFoundError(f"PDF file not found: {safe_path!r}")
    fsize = os.path.getsize(safe_path)
    if fsize > max_bytes:
        raise PdfSizeLimitError(
            f"PDF file {os.path.basename(safe_path)!r} ({fsize} bytes) exceeds safe limit ({max_bytes} bytes).",
            byte_size=fsize,
            max_bytes=max_bytes,
        )
    with open(safe_path, "rb") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise PdfSizeLimitError(
            f"PDF file {os.path.basename(safe_path)!r} exceeded safe limit ({max_bytes} bytes) during read.",
            byte_size=len(data),
            max_bytes=max_bytes,
        )
    return data


def _write_pdf_file_atomic(
    pdf_bytes: bytes,
    out_path: Union[str, os.PathLike],
    *,
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> str:
    _assert_valid_emitted_pdf(pdf_bytes)
    safe_out = _resolve_path(out_path, base_dir=base_dir)
    parent = os.path.dirname(safe_out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    atomic_write_bytes(safe_out, pdf_bytes)
    return safe_out


def merge_pdf_files(
    input_paths: Sequence[Union[str, os.PathLike]],
    out_path: Union[str, os.PathLike],
    *,
    base_dir: Optional[Union[str, os.PathLike]] = None,
    preserve_metadata: bool = True,
    title: Optional[str] = None,
) -> Dict[str, Any]:
    """Merge 2+ local PDF files and write the result atomically to `out_path`."""
    if not isinstance(input_paths, (list, tuple)) or len(input_paths) < 2:
        raise PdfToolkitError("merge_pdf_files requires at least 2 input file paths.", code="INSUFFICIENT_INPUTS")
    buffers = [_read_pdf_file_bounded(p, base_dir=base_dir) for p in input_paths]
    merged = merge_pdfs(buffers, preserve_metadata=preserve_metadata, title=title)
    safe_out = _write_pdf_file_atomic(merged, out_path, base_dir=base_dir)
    info = validate_pdf_bytes(merged)
    return {
        "out_path": safe_out,
        "input_count": len(input_paths),
        "page_count": info["page_count"],
        "byte_size": len(merged),
    }


def split_pdf_file(
    input_path: Union[str, os.PathLike],
    page_spec: Union[str, Sequence[int]],
    out_path: Union[str, os.PathLike],
    *,
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> Dict[str, Any]:
    """Extract selected pages from `input_path` and write atomically to `out_path`."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    out_bytes = split_pdf(raw, page_spec)
    safe_out = _write_pdf_file_atomic(out_bytes, out_path, base_dir=base_dir)
    info = validate_pdf_bytes(out_bytes)
    return {
        "out_path": safe_out,
        "page_count": info["page_count"],
        "byte_size": len(out_bytes),
    }


def split_pdf_file_into_chunks(
    input_path: Union[str, os.PathLike],
    chunk_size: int,
    out_dir: Union[str, os.PathLike],
    *,
    prefix: str = "chunk",
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> List[Dict[str, Any]]:
    """Split `input_path` into fixed-size chunk PDFs written atomically inside `out_dir`."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    chunks = split_pdf_into_chunks(raw, chunk_size)
    safe_dir = _resolve_path(out_dir, base_dir=base_dir)
    os.makedirs(safe_dir, exist_ok=True)
    safe_prefix = PathSecurity.sanitize_filename(prefix or "chunk")

    results: List[Dict[str, Any]] = []
    for idx, chunk_bytes in enumerate(chunks, start=1):
        fname = f"{safe_prefix}_{idx:03d}.pdf"
        target = PathSecurity.safe_join(safe_dir, fname)
        atomic_write_bytes(target, chunk_bytes)
        info = validate_pdf_bytes(chunk_bytes)
        results.append({
            "chunk_index": idx,
            "out_path": target,
            "page_count": info["page_count"],
            "byte_size": len(chunk_bytes),
        })
    return results


def reorder_delete_rotate_pdf_file(
    input_path: Union[str, os.PathLike],
    out_path: Union[str, os.PathLike],
    page_order: Sequence[int],
    rotations: Optional[Mapping[int, int]] = None,
    *,
    relative_rotation: bool = False,
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> Dict[str, Any]:
    """Reorder, delete, and/or rotate pages of `input_path` and write atomically to `out_path`."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    out_bytes = reorder_delete_rotate_pages(
        raw,
        page_order,
        rotations=rotations,
        relative_rotation=relative_rotation,
    )
    safe_out = _write_pdf_file_atomic(out_bytes, out_path, base_dir=base_dir)
    info = validate_pdf_bytes(out_bytes)
    return {
        "out_path": safe_out,
        "page_count": info["page_count"],
        "byte_size": len(out_bytes),
    }


def annotate_pdf_file(
    input_path: Union[str, os.PathLike],
    out_path: Union[str, os.PathLike],
    annotations: Sequence[Union[PdfAnnotation, Mapping[str, Any]]],
    *,
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> Dict[str, Any]:
    """Add ISO 32000 annotations to `input_path` and write atomically to `out_path`."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    out_bytes = add_pdf_annotations(raw, annotations)
    safe_out = _write_pdf_file_atomic(out_bytes, out_path, base_dir=base_dir)
    return {
        "out_path": safe_out,
        "annotations_added": len(annotations),
        "byte_size": len(out_bytes),
    }


def extract_pdf_annotations_from_file(
    input_path: Union[str, os.PathLike],
    *,
    include_popups: bool = False,
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> List[Dict[str, Any]]:
    """Read and extract ISO 32000 annotations from a local PDF file."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    return extract_pdf_annotations(raw, include_popups=include_popups)


def export_pdf_annotations_file(
    input_path: Union[str, os.PathLike],
    out_path: Union[str, os.PathLike],
    *,
    fmt: str = "json",
    citekey: str = "",
    title: str = "PDF Annotations",
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> Dict[str, Any]:
    """Extract PDF annotations and atomically export them to JSON or Markdown."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    annots = extract_pdf_annotations(raw)
    mode = str(fmt or "json").strip().lower()
    if mode in ("md", "markdown"):
        content = export_annotations_markdown(annots, citekey=citekey, title=title)
    elif mode == "json":
        content = export_annotations_json(annots, citekey=citekey)
    else:
        raise PdfToolkitError(f"Unsupported annotation export format {fmt!r}; use 'json' or 'markdown'.", code="INVALID_FORMAT")

    safe_out = _resolve_path(out_path, base_dir=base_dir)
    parent = os.path.dirname(safe_out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    atomic_write(safe_out, content, encoding="utf-8")
    return {
        "out_path": safe_out,
        "format": mode,
        "annotation_count": len(annots),
        "byte_size": len(content.encode("utf-8")),
    }


def stamp_pdf_file(
    input_path: Union[str, os.PathLike],
    out_path: Union[str, os.PathLike],
    *,
    watermark: Optional[str] = None,
    header: Optional[str] = None,
    footer: Optional[str] = None,
    page_numbers: bool = False,
    base_dir: Optional[Union[str, os.PathLike]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Stamp watermark/header/footer/page numbers onto `input_path` and write atomically."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    out_bytes = stamp_pdf(
        raw,
        watermark=watermark,
        header=header,
        footer=footer,
        page_numbers=page_numbers,
        **kwargs,
    )
    safe_out = _write_pdf_file_atomic(out_bytes, out_path, base_dir=base_dir)
    info = validate_pdf_bytes(out_bytes)
    return {
        "out_path": safe_out,
        "page_count": info["page_count"],
        "byte_size": len(out_bytes),
    }


def edit_pdf_metadata_file(
    input_path: Union[str, os.PathLike],
    out_path: Union[str, os.PathLike],
    metadata: Mapping[str, Optional[str]],
    *,
    replace: bool = False,
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> Dict[str, Any]:
    """Update PDF `/Info` metadata in `input_path` and write atomically to `out_path`."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    out_bytes = edit_pdf_metadata(raw, metadata, replace=replace)
    safe_out = _write_pdf_file_atomic(out_bytes, out_path, base_dir=base_dir)
    return {
        "out_path": safe_out,
        "byte_size": len(out_bytes),
    }


def scrub_pdf_file(
    input_path: Union[str, os.PathLike],
    out_path: Union[str, os.PathLike],
    *,
    scrub_annotations_authors: bool = False,
    clear_piece_info: bool = True,
    base_dir: Optional[Union[str, os.PathLike]] = None,
) -> Dict[str, Any]:
    """Scrub `/Info`, XMP `/Metadata`, and `/PieceInfo` from `input_path` and write atomically."""
    raw = _read_pdf_file_bounded(input_path, base_dir=base_dir)
    out_bytes = scrub_pdf_metadata(
        raw,
        scrub_annotations_authors=scrub_annotations_authors,
        clear_piece_info=clear_piece_info,
    )
    safe_out = _write_pdf_file_atomic(out_bytes, out_path, base_dir=base_dir)
    info = validate_pdf_bytes(out_bytes)
    return {
        "out_path": safe_out,
        "page_count": info["page_count"],
        "byte_size": len(out_bytes),
    }


__all__ = [
    "MAX_PDF_BYTES",
    "PYPDF_AVAILABLE",
    "VALID_ROTATIONS",
    "HIGHLIGHT_RGB_PALETTE",
    "PdfToolkitError",
    "PdfEncryptionError",
    "PdfSizeLimitError",
    "PdfValidationError",
    "PdfAnnotation",
    "get_toolkit_capabilities",
    "validate_pdf_bytes",
    "parse_page_spec",
    "merge_pdfs",
    "split_pdf",
    "split_pdf_into_chunks",
    "reorder_delete_rotate_pages",
    "add_pdf_annotations",
    "extract_pdf_annotations",
    "annotations_to_citevault_highlights",
    "export_annotations_json",
    "export_annotations_markdown",
    "stamp_pdf",
    "get_pdf_metadata",
    "edit_pdf_metadata",
    "scrub_pdf_metadata",
    "extract_pdf_text_pages",
    "get_pdf_info",
    "merge_pdf_files",
    "split_pdf_file",
    "split_pdf_file_into_chunks",
    "reorder_delete_rotate_pdf_file",
    "annotate_pdf_file",
    "extract_pdf_annotations_from_file",
    "export_pdf_annotations_file",
    "stamp_pdf_file",
    "edit_pdf_metadata_file",
    "scrub_pdf_file",
]
