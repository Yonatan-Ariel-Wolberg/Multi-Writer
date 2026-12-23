"""
Multi-Writer — Embedded Offline Local PDF Reader & Highlight-to-Note Extractor
======================================================================
Module:       multi_writer.references.pdf_reader
Layer:        References
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib + optional pypdf + optional local pdftoppm/gs;
              optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat

Purpose:
    Provides an embedded 100% offline local PDF reader (`LocalPdfDocument` +
    `LocalPdfReaderWidget`) with per-page text extraction via `pypdf` (with a
    pure-Python fallback), optional local page rasterisation via `pdftoppm` or
    Ghostscript (`gs -dSAFER`), persistent per-reference highlights & notes
    (`yellow`, `green`, `blue`, `pink`), search-within-PDF, and 1-click
    "Extract Highlight -> Quote + Citation" formatting in Markdown and LaTeX.

Key Invariants & Design Notes:
    - Strict air-gap: zero network imports, zero external URLs, zero cloud calls.
    - All sidecar highlight persistence uses `atomic_write` from
      `multi_writer.core.recovery`.
    - Page image rendering invokes local `pdftoppm` or `gs -dSAFER` strictly
      with `shell=False` and validated real file paths, cleaning temporary
      render caches on shutdown.
    - Supports Light, Dark, and Book Sepia (`#faf4e6` / `#f5eedf`) themes via
      `get_theme_tokens()` and runs seamlessly under both real PySide6 and
      headless stub mode.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from typing import Any, Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write
from ..ui.qt_compat import (
    QT_AVAILABLE,
    QtCore,
    QtGui,
    QtWidgets,
    Signal,
)
from ..ui.theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("references.pdf_reader")

VALID_HIGHLIGHT_COLORS: Tuple[str, ...] = ("yellow", "green", "blue", "pink")

HIGHLIGHT_COLOR_HEX: Dict[str, Dict[str, str]] = {
    "yellow": {"bg": "#fef08a", "border": "#ca8a04", "fg": "#422006"},
    "green": {"bg": "#bbf7d0", "border": "#16a34a", "fg": "#052e16"},
    "blue": {"bg": "#bfdbfe", "border": "#2563eb", "fg": "#172554"},
    "pink": {"bg": "#fbcfe8", "border": "#db2777", "fg": "#500724"},
}

_LATEX_SPECIAL_MAP: Dict[str, str] = {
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
_LATEX_SPECIAL_RE = re.compile(r"[\\&%$#_{}~^]")
_SAFE_CITEKEY_RE = re.compile(r"[^A-Za-z0-9_.:/\-]+")
_MAX_PDF_FALLBACK_FILE_BYTES = 50 * 1024 * 1024  # 50 MiB
_MAX_PDF_STREAM_DECOMP_BYTES = 2 * 1024 * 1024   # 2 MiB per FlateDecode stream
_MAX_PDF_TOTAL_DECOMP_BYTES = 16 * 1024 * 1024   # 16 MiB total decompressed budget
_MAX_PDF_DECOMP_RATIO = 100.0


class EncryptedPdfError(ValueError):
    """Raised when attempting to read a password-encrypted PDF without decryption."""


def _safe_page_int(val: Any, default: int = 1, min_val: int = 1) -> int:
    import math as _math
    if val is None or isinstance(val, bool):
        return default
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if not _math.isfinite(fv):
        return default
    return max(min_val, int(fv))


def _utc_now_iso() -> str:
    """Returns a timezone-aware UTC ISO-8601 timestamp string."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_color(color: Optional[str]) -> str:
    """Normalizes highlight color to one of yellow, green, blue, or pink."""
    c = str(color or "yellow").strip().lower()
    return c if c in VALID_HIGHLIGHT_COLORS else "yellow"


def _escape_latex_quote(text: str) -> str:
    """Escapes all 10 LaTeX special characters in a single pass, blocking \\write18 and command injection."""
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(text or ""))
    return _LATEX_SPECIAL_RE.sub(lambda m: _LATEX_SPECIAL_MAP[m.group(0)], clean)


def format_highlight_quote(
    quote: str,
    citekey: str = "",
    page: int = 1,
    fmt: str = "markdown",
    note: str = "",
    *,
    include_note: bool = False,
) -> str:
    """
    Formats a highlighted PDF passage into a clean Quote + Citation snippet.

    - Markdown: ``> "quote" [@citekey, p. N]``
    - LaTeX:    ``\\begin{quote}...\\end{quote}\\cite[p.~N]{citekey}``
    """
    clean_quote = re.sub(r"\s+", " ", str(quote or "")).strip()
    clean_key = _SAFE_CITEKEY_RE.sub("_", str(citekey or "").strip()).strip("_") if str(citekey or "").strip() else ""
    clean_note = re.sub(r"[\r\n\s]+", " ", str(note or "")).strip()
    page_num = _safe_page_int(page, default=1, min_val=1)
    mode = str(fmt or "markdown").strip().lower()

    if mode in ("latex", "tex"):
        escaped = _escape_latex_quote(clean_quote)
        if clean_key:
            out = f"\\begin{{quote}}\n{escaped}\n\\end{{quote}}\\cite[p.~{page_num}]{{{clean_key}}}"
        else:
            out = f"\\begin{{quote}}\n{escaped}\n\\end{{quote}} % p. {page_num}"
        if include_note and clean_note:
            safe_note = _escape_latex_quote(clean_note).replace("\r", " ").replace("\n", " ")
            out += f"\n% Note: {safe_note}"
        return out

    # Default: clean Pandoc/Markdown blockquote + citation
    if clean_key:
        out = f'> "{clean_quote}" [@{clean_key}, p. {page_num}]'
    else:
        out = f'> "{clean_quote}" (p. {page_num})'
    if include_note and clean_note:
        out += f"\n> — *Note: {clean_note}*"
    return out


def _fallback_extract_pdf_pages_pure_python(pdf_path: str) -> List[str]:
    """
    Pure-Python minimal PDF text extractor used only when `pypdf` is unavailable
    or fails on a non-standard PDF stream. Enforces strict FlateDecode zip-bomb
    decompression caps and rejects encrypted PDFs instead of reading ciphertext.
    """
    try:
        fsize = os.path.getsize(pdf_path)
        if fsize > _MAX_PDF_FALLBACK_FILE_BYTES:
            raise ValueError(
                f"PDF file size ({fsize} bytes) exceeds safe pure-Python fallback limit "
                f"({_MAX_PDF_FALLBACK_FILE_BYTES} bytes)."
            )
        with open(pdf_path, "rb") as fh:
            raw = fh.read(_MAX_PDF_FALLBACK_FILE_BYTES + 1)
    except OSError as exc:
        log_suppressed(_logger, f"Fallback PDF read failed for {pdf_path}", exc)
        return []

    if not raw.startswith(b"%PDF"):
        return []

    if re.search(rb"/Encrypt\b", raw):
        raise EncryptedPdfError(f"PDF {os.path.basename(pdf_path)!r} is encrypted; cannot extract plaintext.")

    import zlib

    streams: List[bytes] = []
    total_decomp_bytes = 0
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, flags=re.DOTALL):
        chunk = match.group(1)
        try:
            decomp = zlib.decompressobj()
            out_bytes = decomp.decompress(chunk, _MAX_PDF_STREAM_DECOMP_BYTES + 1)
            if len(out_bytes) > _MAX_PDF_STREAM_DECOMP_BYTES or decomp.unconsumed_tail:
                raise ValueError(
                    f"PDF FlateDecode stream exceeded safe decompression cap ({_MAX_PDF_STREAM_DECOMP_BYTES} bytes)"
                )
            if len(chunk) > 0 and len(out_bytes) > 256 * 1024 and (len(out_bytes) / float(len(chunk))) > _MAX_PDF_DECOMP_RATIO:
                raise ValueError(
                    f"PDF FlateDecode zip-bomb ratio exceeded ({len(out_bytes)} from {len(chunk)} bytes)"
                )
            total_decomp_bytes += len(out_bytes)
            if total_decomp_bytes > _MAX_PDF_TOTAL_DECOMP_BYTES:
                raise ValueError(
                    f"PDF cumulative FlateDecode budget exceeded ({_MAX_PDF_TOTAL_DECOMP_BYTES} bytes)"
                )
            streams.append(out_bytes)
        except zlib.error as exc:
            log_suppressed(_logger, "PDF stream is not FlateDecode-compressed; treating as raw text stream", exc)
            streams.append(chunk[:_MAX_PDF_STREAM_DECOMP_BYTES])

    pages: List[str] = []
    for st in streams:
        parts: List[str] = []
        # Extract literal PDF strings inside (...) followed by Tj or TJ array elements
        for m_tj in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", st):
            parts.append(m_tj.group(1).decode("latin-1", errors="replace"))
        for m_arr in re.finditer(rb"\[(.*?)\]\s*TJ", st, flags=re.DOTALL):
            for m_str in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", m_arr.group(1)):
                parts.append(m_str.group(1).decode("latin-1", errors="replace"))
        if parts:
            text = " ".join(p.replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\") for p in parts)
            pages.append(re.sub(r"\s+", " ", text).strip())

    return pages or [""]


class LocalPdfDocument:
    """
    Pure-Python offline local PDF text reader, page-image rasteriser, and
    persistent highlight/note store. Zero network calls.
    """

    def __init__(
        self,
        pdf_path: str = "",
        citekey: str = "",
        sidecar_path: Optional[str] = None,
    ) -> None:
        self.pdf_path: str = ""
        self.citekey: str = str(citekey or "").strip()
        self.sidecar_path: Optional[str] = sidecar_path
        self.pages_text: List[str] = []
        self.highlights: List[Dict[str, Any]] = []
        self._render_cache_dir: Optional[str] = None
        if pdf_path:
            self.load(pdf_path, citekey=self.citekey, sidecar_path=sidecar_path)

    @property
    def page_count(self) -> int:
        return len(self.pages_text)

    def default_sidecar_path(self) -> Optional[str]:
        if self.sidecar_path:
            return self.sidecar_path
        if self.pdf_path:
            return f"{self.pdf_path}.highlights.json"
        return None

    def load(
        self,
        pdf_path: str,
        citekey: str = "",
        sidecar_path: Optional[str] = None,
    ) -> int:
        """Loads a local PDF file offline via pypdf (with pure-Python fallback) and loads saved highlights."""
        if not pdf_path or not os.path.isfile(pdf_path):
            raise FileNotFoundError(f"Local PDF file not found: {pdf_path!r}")

        self.pdf_path = os.path.realpath(pdf_path)
        if citekey:
            self.citekey = str(citekey).strip()
        if sidecar_path is not None:
            self.sidecar_path = sidecar_path

        extracted: List[str] = []
        used_pypdf = False
        try:
            from pypdf import PdfReader
            try:
                from pypdf.errors import FileNotDecryptedError
            except ImportError:
                FileNotDecryptedError = ()  # type: ignore[misc,assignment]

            reader = PdfReader(self.pdf_path)
            if getattr(reader, "is_encrypted", False):
                dec_ok = False
                try:
                    dec_res = reader.decrypt("")
                    dec_ok = bool(dec_res)
                except Exception as dec_exc:
                    log_suppressed(_logger, f"Empty-password PDF decrypt attempt failed for {self.pdf_path}", dec_exc)
                    dec_ok = False
                if not dec_ok:
                    raise EncryptedPdfError(
                        f"PDF is password-encrypted and cannot be read without decryption: {os.path.basename(self.pdf_path)!r}"
                    )
            for idx, page in enumerate(reader.pages, start=1):
                try:
                    txt = page.extract_text() or ""
                except FileNotDecryptedError as enc_exc:
                    raise EncryptedPdfError(
                        f"PDF is password-encrypted and cannot be read: {os.path.basename(self.pdf_path)!r}"
                    ) from enc_exc
                except Exception as exc:
                    log_suppressed(_logger, f"pypdf extract_text failed on page {idx} of {self.pdf_path}", exc)
                    txt = ""
                extracted.append(txt)
            used_pypdf = True
        except EncryptedPdfError:
            raise
        except Exception as exc:
            if type(exc).__name__ == "FileNotDecryptedError" or "not been decrypted" in str(exc).lower():
                raise EncryptedPdfError(
                    f"PDF is password-encrypted and cannot be read: {os.path.basename(self.pdf_path)!r}"
                ) from exc
            log_suppressed(_logger, f"pypdf unavailable or failed for {self.pdf_path}; using pure-Python fallback", exc)

        if not used_pypdf:
            extracted = _fallback_extract_pdf_pages_pure_python(self.pdf_path)

        self.pages_text = extracted
        self.highlights = []
        sc_path = self.default_sidecar_path()
        if sc_path and os.path.isfile(sc_path):
            self.load_highlights(sc_path)
        return self.page_count

    def get_page_text(self, page_number: int) -> str:
        """Returns 1-indexed page text (empty string if out of bounds)."""
        idx = int(page_number) - 1
        if 0 <= idx < len(self.pages_text):
            return self.pages_text[idx]
        return ""

    def get_all_pages_text(self) -> List[str]:
        """Returns a defensive copy of all extracted page texts."""
        return list(self.pages_text)

    def search(self, query: str, *, case_sensitive: bool = False) -> List[Dict[str, Any]]:
        """Searches extracted PDF pages offline and returns per-page matches with context snippets."""
        needle = str(query or "").strip()
        if not needle or not self.pages_text:
            return []

        flags = 0 if case_sensitive else re.IGNORECASE
        pattern = re.compile(re.escape(needle), flags)
        hits: List[Dict[str, Any]] = []

        for page_num, text in enumerate(self.pages_text, start=1):
            matches = list(pattern.finditer(text or ""))
            if not matches:
                continue
            first = matches[0]
            start = max(0, first.start() - 40)
            end = min(len(text), first.end() + 60)
            snippet = re.sub(r"\s+", " ", text[start:end]).strip()
            hits.append(
                {
                    "page": page_num,
                    "match_count": len(matches),
                    "start": first.start(),
                    "end": first.end(),
                    "snippet": snippet,
                }
            )
        return hits

    @staticmethod
    def available_render_backend() -> Optional[str]:
        """Detects local offline PDF page rasteriser (`pdftoppm` or `gs`) without network access."""
        if shutil.which("pdftoppm"):
            return "pdftoppm"
        if shutil.which("gs"):
            return "gs"
        return None

    def render_page_image(
        self,
        page_number: int,
        dpi: int = 120,
        output_dir: Optional[str] = None,
    ) -> Optional[str]:
        """
        Optionally renders a single 1-indexed PDF page to a local PNG image via
        `pdftoppm` or Ghostscript (`gs -dSAFER`). Never calls the network.
        Returns the rendered PNG path or None if rendering is unavailable.
        """
        if not self.pdf_path or not os.path.isfile(self.pdf_path):
            return None
        page_num = int(page_number)
        if page_num < 1 or (self.page_count > 0 and page_num > self.page_count):
            return None
        dpi_clamped = max(72, min(300, int(dpi or 120)))

        backend = self.available_render_backend()
        if not backend:
            return None

        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
            target_dir = output_dir
        else:
            if not self._render_cache_dir or not os.path.isdir(self._render_cache_dir):
                self._render_cache_dir = tempfile.mkdtemp(prefix="mw_pdf_pages_")
            target_dir = self._render_cache_dir

        out_png = os.path.join(target_dir, f"page_{page_num:04d}_{dpi_clamped}dpi.png")
        try:
            if backend == "pdftoppm":
                out_prefix = os.path.join(target_dir, f"page_{page_num:04d}_{dpi_clamped}dpi")
                cmd = [
                    shutil.which("pdftoppm") or "pdftoppm",
                    "-png",
                    "-r",
                    str(dpi_clamped),
                    "-f",
                    str(page_num),
                    "-l",
                    str(page_num),
                    "-singlefile",
                    self.pdf_path,
                    out_prefix,
                ]
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=20,
                    shell=False,
                    check=False,
                )
            else:
                cmd = [
                    shutil.which("gs") or "gs",
                    "-q",
                    "-dSAFER",
                    "-dBATCH",
                    "-dNOPAUSE",
                    "-sDEVICE=png16m",
                    f"-r{dpi_clamped}",
                    f"-dFirstPage={page_num}",
                    f"-dLastPage={page_num}",
                    f"-sOutputFile={out_png}",
                    self.pdf_path,
                ]
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=20,
                    shell=False,
                    check=False,
                )
            if proc.returncode == 0 and os.path.isfile(out_png) and os.path.getsize(out_png) > 0:
                return out_png
            _logger.warning("Local PDF page render (%s) failed with code %s", backend, proc.returncode)
            return None
        except Exception as exc:
            log_suppressed(_logger, f"Local PDF page rendering failed via {backend}", exc)
            return None

    def cleanup_render_cache(self) -> None:
        """Removes any temporary page-render cache directory created by this document."""
        if self._render_cache_dir and os.path.isdir(self._render_cache_dir):
            try:
                shutil.rmtree(self._render_cache_dir, ignore_errors=False)
            except OSError as exc:
                log_suppressed(_logger, f"Could not remove PDF render cache {self._render_cache_dir}", exc)
            self._render_cache_dir = None

    def ocr_page_if_scanned(
        self,
        page_index: int = 0,
        *,
        lang: str = "eng",
        dpi: int = 200,
        timeout_sec: float = 30.0,
    ) -> Dict[str, Any]:
        """Runs optional local Tesseract OCR on 0-indexed `page_index` ONLY if extracted text is empty."""
        if not self.pdf_path:
            return {
                "ok": False,
                "ocr_used": False,
                "text": "",
                "page_index": int(page_index),
                "engine": None,
                "tesseract_available": bool(shutil.which("tesseract")),
                "message": "No local PDF file is loaded.",
            }
        return ocr_pdf_page_if_scanned(
            self.pdf_path,
            page_index,
            lang=lang,
            dpi=dpi,
            timeout_sec=timeout_sec,
        )

    # ------------------------------------------------------------------
    # Persistent Highlights & Notes
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_highlight_dict(raw: Dict[str, Any], default_citekey: str = "") -> Dict[str, Any]:
        return {
            "id": str(raw.get("id") or f"hl_{uuid.uuid4().hex[:10]}"),
            "citekey": str(raw.get("citekey") or default_citekey or "").strip(),
            "page": _safe_page_int(raw.get("page"), default=1, min_val=1),
            "quote": str(raw.get("quote") or "").strip(),
            "note": str(raw.get("note") or "").strip(),
            "color": _normalize_color(raw.get("color")),
            "created_at": str(raw.get("created_at") or _utc_now_iso()),
        }

    def set_highlights(self, highlights: Optional[List[Dict[str, Any]]]) -> None:
        """Replaces in-memory highlights with normalized copies, skipping corrupt items safely."""
        clean_list: List[Dict[str, Any]] = []
        for h in (highlights or []):
            if not isinstance(h, dict) or not str(h.get("quote") or "").strip():
                continue
            try:
                clean_list.append(self._normalize_highlight_dict(h, default_citekey=self.citekey))
            except (TypeError, ValueError, OverflowError) as exc:
                log_suppressed(_logger, "Skipping malformed highlight entry during normalization", exc)
        self.highlights = clean_list

    def add_highlight(
        self,
        page: int,
        quote: str,
        note: str = "",
        color: str = "yellow",
        citekey: Optional[str] = None,
        highlight_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates and appends a validated highlight record."""
        clean_quote = str(quote or "").strip()
        if not clean_quote:
            raise ValueError("Highlight quote cannot be empty.")
        record = {
            "id": str(highlight_id or f"hl_{uuid.uuid4().hex[:10]}"),
            "citekey": str(citekey if citekey is not None else self.citekey).strip(),
            "page": _safe_page_int(page, default=1, min_val=1),
            "quote": clean_quote,
            "note": str(note or "").strip(),
            "color": _normalize_color(color),
            "created_at": _utc_now_iso(),
        }
        self.highlights.append(record)
        return dict(record)

    def update_highlight(
        self,
        highlight_id: str,
        *,
        note: Optional[str] = None,
        color: Optional[str] = None,
        quote: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Updates an existing highlight by id."""
        for hl in self.highlights:
            if hl.get("id") == highlight_id:
                if note is not None:
                    hl["note"] = str(note).strip()
                if color is not None:
                    hl["color"] = _normalize_color(color)
                if quote is not None and str(quote).strip():
                    hl["quote"] = str(quote).strip()
                return dict(hl)
        return None

    def delete_highlight(self, highlight_id: str) -> bool:
        """Removes a highlight by id; returns True if found and deleted."""
        before = len(self.highlights)
        self.highlights = [h for h in self.highlights if h.get("id") != highlight_id]
        return len(self.highlights) < before

    def get_highlights(self, page: Optional[int] = None) -> List[Dict[str, Any]]:
        """Returns all highlights or highlights on a specific 1-indexed page."""
        if page is None:
            return [dict(h) for h in self.highlights]
        p = int(page)
        return [dict(h) for h in self.highlights if int(h.get("page", 0)) == p]

    def save_highlights(self, sidecar_path: Optional[str] = None) -> str:
        """Atomically persists highlights to a JSON sidecar file."""
        target = sidecar_path or self.default_sidecar_path()
        if not target:
            raise ValueError("No sidecar path or loaded PDF path available for saving highlights.")
        payload = {
            "version": 1,
            "citekey": self.citekey,
            "pdf_path": self.pdf_path,
            "highlights": self.highlights,
        }
        atomic_write(target, json.dumps(payload, indent=2, ensure_ascii=False))
        return target

    def load_highlights(self, sidecar_path: Optional[str] = None) -> List[Dict[str, Any]]:
        """Loads highlights from a JSON sidecar file."""
        target = sidecar_path or self.default_sidecar_path()
        if not target or not os.path.isfile(target) or os.path.getsize(target) == 0:
            return []
        try:
            with open(target, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            items = raw.get("highlights", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            self.set_highlights(items)
            return self.get_highlights()
        except Exception as exc:
            log_suppressed(_logger, f"Failed loading PDF highlights sidecar {target}", exc)
            return []

    def format_highlight(
        self,
        highlight: Dict[str, Any],
        fmt: str = "markdown",
        *,
        include_note: bool = False,
    ) -> str:
        """Formats a highlight dict into Markdown or LaTeX quote + citation."""
        return format_highlight_quote(
            quote=str(highlight.get("quote", "")),
            citekey=str(highlight.get("citekey") or self.citekey),
            page=int(highlight.get("page", 1)),
            fmt=fmt,
            note=str(highlight.get("note", "")),
            include_note=include_note,
        )


# ==============================================================================
# Qt / Headless Widget Implementation
# ==============================================================================

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QComboBox = QtWidgets.QComboBox
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QLineEdit = QtWidgets.QLineEdit
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QPushButton = QtWidgets.QPushButton
    QScrollArea = QtWidgets.QScrollArea
    QSpinBox = QtWidgets.QSpinBox
    QSplitter = QtWidgets.QSplitter
    QStackedWidget = QtWidgets.QStackedWidget
    QTextEdit = QtWidgets.QTextEdit
    QVBoxLayout = QtWidgets.QVBoxLayout
    QWidget = QtWidgets.QWidget
    Qt = QtCore.Qt
    QPixmap = QtGui.QPixmap
else:

    class _DummySignal:
        def __init__(self) -> None:
            self._cbs: List[Any] = []

        def connect(self, cb: Any) -> None:
            if callable(cb) and cb not in self._cbs:
                self._cbs.append(cb)

        def disconnect(self, cb: Any = None) -> None:
            if cb is None:
                self._cbs.clear()
            elif cb in self._cbs:
                self._cbs.remove(cb)

        def emit(self, *args: Any, **kwargs: Any) -> None:
            for cb in list(self._cbs):
                cb(*args, **kwargs)

    class _DummyTextCursor:
        def __init__(self, selected: str = "") -> None:
            self._selected = selected

        def selectedText(self) -> str:
            return self._selected

    class _DummyWidget:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._signals: Dict[str, _DummySignal] = {}
            self._text: str = str(args[0]) if (args and isinstance(args[0], str)) else ""
            self._selected_text: str = ""
            self._stylesheet: str = ""
            self._items: List[Any] = []
            self._current_row: int = -1
            self._current_index: int = 0
            self._value: int = 1
            self._min: int = 1
            self._max: int = 1
            self._enabled: bool = True
            self._pixmap: Any = None
            self._data: Dict[int, Any] = {}

        def __getattr__(self, name: str) -> Any:
            if name.startswith("_"):
                raise AttributeError(name)
            if name.endswith("Changed") or name in ("clicked", "returnPressed", "itemDoubleClicked"):
                if name not in self._signals:
                    self._signals[name] = _DummySignal()
                return self._signals[name]
            return lambda *a, **k: self

        def setStyleSheet(self, css: str = "") -> None:
            self._stylesheet = str(css)

        def styleSheet(self) -> str:
            return self._stylesheet

        def text(self) -> str:
            return self._text

        def setText(self, val: str) -> None:
            self._text = str(val)

        def toPlainText(self) -> str:
            return self._text

        def setPlainText(self, val: str) -> None:
            self._text = str(val)

        def setSelectedText(self, val: str) -> None:
            self._selected_text = str(val)

        def textCursor(self) -> _DummyTextCursor:
            return _DummyTextCursor(self._selected_text)

        def addItems(self, items: List[str]) -> None:
            for it in items:
                self._items.append(str(it))
            if self._items and not self._text:
                self._text = self._items[0]

        def currentText(self) -> str:
            return self._text or (str(self._items[0]) if self._items else "")

        def setCurrentText(self, val: str) -> None:
            self._text = str(val)

        def setRange(self, lo: int, hi: int) -> None:
            self._min = int(lo)
            self._max = max(int(lo), int(hi))
            self._value = max(self._min, min(self._max, self._value))

        def setValue(self, val: int) -> None:
            clamped = max(self._min, min(self._max, int(val)))
            changed = clamped != self._value
            self._value = clamped
            if changed and "valueChanged" in self._signals:
                self._signals["valueChanged"].emit(self._value)

        def value(self) -> int:
            return self._value

        def setEnabled(self, flag: bool) -> None:
            self._enabled = bool(flag)

        def isEnabled(self) -> bool:
            return self._enabled

        def clear(self) -> None:
            self._items.clear()
            self._current_row = -1

        def addItem(self, item: Any) -> None:
            self._items.append(item)

        def count(self) -> int:
            return len(self._items)

        def item(self, row: int) -> Any:
            if 0 <= row < len(self._items):
                return self._items[row]
            return None

        def currentRow(self) -> int:
            return self._current_row

        def setCurrentRow(self, row: int) -> None:
            self._current_row = int(row)
            if "currentRowChanged" in self._signals:
                self._signals["currentRowChanged"].emit(self._current_row)

        def currentItem(self) -> Any:
            return self.item(self._current_row)

        def addWidget(self, widget: Any) -> int:
            self._items.append(widget)
            return len(self._items) - 1

        def setCurrentIndex(self, idx: int) -> None:
            self._current_index = int(idx)

        def currentIndex(self) -> int:
            return self._current_index

        def setPixmap(self, pixmap: Any) -> None:
            self._pixmap = pixmap

        def setData(self, role: int, value: Any) -> None:
            self._data[int(role)] = value

        def data(self, role: int) -> Any:
            return self._data.get(int(role))

        def blockSignals(self, _flag: bool) -> bool:
            return False

        def close(self) -> bool:
            return True

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QLabel = _DummyWidget
    QLineEdit = _DummyWidget
    QPushButton = _DummyWidget
    QComboBox = _DummyWidget
    QSpinBox = _DummyWidget
    QSplitter = _DummyWidget
    QTextEdit = _DummyWidget
    QListWidget = _DummyWidget
    QListWidgetItem = _DummyWidget
    QScrollArea = _DummyWidget
    QStackedWidget = _DummyWidget

    class QPixmap:
        def __init__(self, path: str = "") -> None:
            self._path = path
            self._valid = bool(path and os.path.isfile(path))

        def isNull(self) -> bool:
            return not self._valid

    class Qt:
        class Orientation:
            Horizontal = 1
            Vertical = 2

        class AlignmentFlag:
            AlignCenter = 0

        class ItemDataRole:
            UserRole = 256


class LocalPdfReaderWidget(QWidget):
    """
    Embedded offline local PDF reader widget with page navigation, search-within-PDF,
    page text/image viewer, highlight management, and 1-click Quote + Citation extraction.
    """

    quote_extracted = Signal(str)
    annotation_saved = Signal(str, dict)

    def __init__(self, parent: Any = None, document: Optional[LocalPdfDocument] = None) -> None:
        super().__init__(parent)
        self.document: LocalPdfDocument = document if document is not None else LocalPdfDocument()
        self.reference_manager: Optional[Any] = None
        self._current_page: int = 1
        self._theme_mode: str = "light"
        self._is_dark_theme: bool = False
        self._last_search_hits: List[Dict[str, Any]] = []
        self._search_cursor_idx: int = -1
        self._highlight_ids: List[str] = []

        root_layout = QVBoxLayout(self)

        # Row 1: Page Navigation & View Mode Bar
        nav_bar = QHBoxLayout()
        self.lbl_title = QLabel("<b>Offline PDF Reader</b>")
        self.btn_prev = QPushButton("Prev")
        self.btn_prev.clicked.connect(lambda _checked=False: self.prev_page())

        self.spin_page = QSpinBox()
        self.spin_page.setRange(1, 1)
        self.spin_page.setValue(1)
        self.spin_page.valueChanged.connect(self._on_page_spinner_changed)

        self.lbl_page_count = QLabel("/ 0")

        self.btn_next = QPushButton("Next")
        self.btn_next.clicked.connect(lambda _checked=False: self.next_page())

        self.cb_view_mode = QComboBox()
        self.cb_view_mode.addItems(["Text View", "Rendered Page"])
        self.cb_view_mode.currentTextChanged.connect(lambda _txt="": self._render_current_page())

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search within PDF...")
        self.txt_search.returnPressed.connect(lambda: self.search_text())

        self.btn_search = QPushButton("Find")
        self.btn_search.clicked.connect(lambda _checked=False: self.search_text())

        self.lbl_search_status = QLabel("")

        nav_bar.addWidget(self.lbl_title)
        nav_bar.addWidget(self.btn_prev)
        nav_bar.addWidget(self.spin_page)
        nav_bar.addWidget(self.lbl_page_count)
        nav_bar.addWidget(self.btn_next)
        nav_bar.addWidget(self.cb_view_mode)
        nav_bar.addWidget(self.txt_search)
        nav_bar.addWidget(self.btn_search)
        nav_bar.addWidget(self.lbl_search_status)
        root_layout.addLayout(nav_bar)

        # Main Horizontal Splitter: Page Viewer (Left) | Highlights & Quotes (Right)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Pane: Stacked Text / Rendered Image Viewer
        self.viewer_stack = QStackedWidget()
        self.txt_page_view = QTextEdit()
        self.txt_page_view.setReadOnly(True)
        self.viewer_stack.addWidget(self.txt_page_view)

        self.image_scroll = QScrollArea()
        self.lbl_page_image = QLabel("Switch to Rendered Page when a PDF is loaded.")
        self.lbl_page_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_scroll.setWidget(self.lbl_page_image)
        self.image_scroll.setWidgetResizable(True)
        self.viewer_stack.addWidget(self.image_scroll)
        splitter.addWidget(self.viewer_stack)

        # Right Pane: Highlights & 1-Click Extract Quote + Citation
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.addWidget(QLabel("<b>Highlights & Notes:</b>"))

        hl_controls = QHBoxLayout()
        self.cb_color = QComboBox()
        self.cb_color.addItems(list(VALID_HIGHLIGHT_COLORS))
        self.txt_highlight_note = QLineEdit()
        self.txt_highlight_note.setPlaceholderText("Optional note...")
        hl_controls.addWidget(self.cb_color)
        hl_controls.addWidget(self.txt_highlight_note)
        right_layout.addLayout(hl_controls)

        self.btn_add_highlight = QPushButton("Add Highlight from Selection")
        self.btn_add_highlight.clicked.connect(lambda _checked=False: self.add_highlight_from_selection())
        right_layout.addWidget(self.btn_add_highlight)

        self.list_highlights = QListWidget()
        right_layout.addWidget(self.list_highlights)

        action_row = QHBoxLayout()
        self.cb_extract_format = QComboBox()
        self.cb_extract_format.addItems(["Markdown", "LaTeX"])

        self.btn_insert_quote = QPushButton("Insert Quote")
        self.btn_insert_quote.setToolTip("Extract selected highlight as Quote + Citation into editor")
        self.btn_insert_quote.clicked.connect(lambda _checked=False: self.extract_selected_quote())

        self.btn_delete_highlight = QPushButton("Delete")
        self.btn_delete_highlight.clicked.connect(lambda _checked=False: self.delete_selected_highlight())

        action_row.addWidget(self.cb_extract_format)
        action_row.addWidget(self.btn_insert_quote)
        action_row.addWidget(self.btn_delete_highlight)
        right_layout.addLayout(action_row)

        splitter.addWidget(right_panel)
        splitter.setSizes([540, 320])
        root_layout.addWidget(splitter)

        self.apply_theme("light")
        if self.document.page_count > 0:
            self._sync_after_load()

    def shutdown(self) -> None:
        """Cleans up temporary rendered page images on teardown."""
        self.document.cleanup_render_cache()

    def load_pdf(
        self,
        pdf_path: str,
        citekey: str = "",
        highlights: Optional[List[Dict[str, Any]]] = None,
        sidecar_path: Optional[str] = None,
        reference_manager: Optional[Any] = None,
    ) -> int:
        """Loads a local PDF document and populates page text and saved highlights."""
        if reference_manager is not None:
            self.reference_manager = reference_manager
        pages = self.document.load(pdf_path, citekey=citekey, sidecar_path=sidecar_path)
        if highlights is not None:
            # Merge metadata highlights with any sidecar highlights without duplicates
            existing_ids = {h.get("id") for h in self.document.highlights}
            merged = list(self.document.highlights)
            for hl in highlights:
                if isinstance(hl, dict) and hl.get("id") not in existing_ids:
                    merged.append(hl)
                    existing_ids.add(hl.get("id"))
            self.document.set_highlights(merged)
        self._sync_after_load()
        return pages

    def _sync_after_load(self) -> None:
        total = self.document.page_count
        self._current_page = 1 if total > 0 else 0
        import html as _html
        safe_fname = _html.escape(os.path.basename(self.document.pdf_path) or "Offline PDF Reader")
        safe_ck = _html.escape(self.document.citekey) if self.document.citekey else ""
        self.lbl_title.setText(
            f"<b>{safe_fname}</b>" + (f" [{safe_ck}]" if safe_ck else "")
        )
        self.spin_page.blockSignals(True)
        self.spin_page.setRange(1, max(1, total))
        self.spin_page.setValue(max(1, self._current_page))
        self.spin_page.blockSignals(False)
        self.lbl_page_count.setText(f"/ {total}")
        self._last_search_hits = []
        self._search_cursor_idx = -1
        self.lbl_search_status.setText("")
        self._render_current_page()
        self._refresh_highlights_list()

    def _on_page_spinner_changed(self, page_num: int) -> None:
        self.go_to_page(page_num)

    def go_to_page(self, page_number: int) -> int:
        """Navigates to the specified 1-indexed page number."""
        total = self.document.page_count
        if total <= 0:
            self._current_page = 0
            self.txt_page_view.setPlainText("")
            return 0
        clamped = max(1, min(total, int(page_number)))
        self._current_page = clamped
        if self.spin_page.value() != clamped:
            self.spin_page.blockSignals(True)
            self.spin_page.setValue(clamped)
            self.spin_page.blockSignals(False)
        self._render_current_page()
        return self._current_page

    def next_page(self) -> int:
        return self.go_to_page(self._current_page + 1)

    def prev_page(self) -> int:
        return self.go_to_page(self._current_page - 1)

    def _render_current_page(self) -> None:
        if self.document.page_count <= 0 or self._current_page < 1:
            self.txt_page_view.setPlainText("No PDF loaded.")
            self.viewer_stack.setCurrentIndex(0)
            return

        page_text = self.document.get_page_text(self._current_page)
        self.txt_page_view.setPlainText(page_text)

        mode = self.cb_view_mode.currentText().strip().lower()
        if "render" in mode or "image" in mode:
            img_path = self.document.render_page_image(self._current_page)
            if img_path:
                pix = QPixmap(img_path)
                if not pix.isNull():
                    self.lbl_page_image.setPixmap(pix)
                    self.viewer_stack.setCurrentIndex(1)
                    return
            self.lbl_page_image.setText(
                "Offline page image rendering requires local 'pdftoppm' or 'gs'. Showing extracted text."
            )
            self.viewer_stack.setCurrentIndex(0)
        else:
            self.viewer_stack.setCurrentIndex(0)

    def search_text(self, query: Optional[str] = None) -> List[Dict[str, Any]]:
        """Searches within the loaded PDF and jumps to the matching page."""
        q = (self.txt_search.text() if query is None else str(query)).strip()
        if query is not None:
            self.txt_search.setText(q)
        if not q:
            self._last_search_hits = []
            self._search_cursor_idx = -1
            self.lbl_search_status.setText("")
            return []

        hits = self.document.search(q)
        self._last_search_hits = hits
        if not hits:
            self._search_cursor_idx = -1
            self.lbl_search_status.setText("0 matches")
            return []

        self._search_cursor_idx = (self._search_cursor_idx + 1) % len(hits)
        target_hit = hits[self._search_cursor_idx]
        self.go_to_page(target_hit["page"])
        total_occ = sum(int(h.get("match_count", 1)) for h in hits)
        self.lbl_search_status.setText(
            f"{total_occ} match(es) on {len(hits)} page(s) — p. {target_hit['page']}"
        )
        return hits

    def _persist_highlights(self) -> None:
        """Persists highlights to sidecar JSON and/or bound ReferenceManager."""
        if self.document.default_sidecar_path():
            try:
                self.document.save_highlights()
            except Exception as exc:
                log_suppressed(_logger, "Could not persist PDF highlights sidecar", exc)

        if self.reference_manager is not None and self.document.citekey:
            try:
                ref = self.reference_manager.get(self.document.citekey)
                if ref is not None:
                    ref.highlights = self.document.get_highlights()
                    self.reference_manager.save()
            except Exception as exc:
                log_suppressed(_logger, f"Could not sync highlights to ReferenceManager for {self.document.citekey}", exc)

    def _refresh_highlights_list(self) -> None:
        self.list_highlights.clear()
        self._highlight_ids.clear()
        for hl in self.document.highlights:
            hl_id = str(hl.get("id", ""))
            self._highlight_ids.append(hl_id)
            quote_preview = str(hl.get("quote", ""))
            if len(quote_preview) > 64:
                quote_preview = quote_preview[:61] + "..."
            note_part = f" — {hl['note']}" if hl.get("note") else ""
            label = f"[p. {hl.get('page', 1)}] [{hl.get('color', 'yellow')}] \"{quote_preview}\"{note_part}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, hl_id)
            self.list_highlights.addItem(item)
        if self._highlight_ids and self.list_highlights.currentRow() < 0:
            self.list_highlights.setCurrentRow(0)

    def add_highlight_from_selection(
        self,
        quote: Optional[str] = None,
        note: Optional[str] = None,
        color: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Creates a highlight from the current text selection (or explicit `quote`),
        persists it cleanly, refreshes the list, and emits `annotation_saved(citekey, record)`.
        """
        selected = quote
        if selected is None:
            try:
                cursor = self.txt_page_view.textCursor()
                # QTextCursor.selectedText() uses U+2029 paragraph separators; normalize to spaces
                selected = (cursor.selectedText() or "").replace("\u2029", " ").strip()
            except Exception as exc:
                log_suppressed(_logger, "Failed reading selected text from PDF viewer", exc)
                selected = ""
        selected = str(selected or "").strip()
        if not selected:
            return None

        hl_color = _normalize_color(color if color is not None else self.cb_color.currentText())
        hl_note = (self.txt_highlight_note.text() if note is None else str(note)).strip()
        page_num = max(1, self._current_page or 1)

        record = self.document.add_highlight(
            page=page_num,
            quote=selected,
            note=hl_note,
            color=hl_color,
            citekey=self.document.citekey,
        )
        self.txt_highlight_note.setText("")
        self._persist_highlights()
        self._refresh_highlights_list()
        if self._highlight_ids:
            self.list_highlights.setCurrentRow(len(self._highlight_ids) - 1)
        self.annotation_saved.emit(self.document.citekey, dict(record))
        return record

    def _resolve_selected_highlight(self, highlight_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if highlight_id is not None:
            for hl in self.document.highlights:
                if hl.get("id") == highlight_id:
                    return hl
            return None
        row = self.list_highlights.currentRow()
        if 0 <= row < len(self._highlight_ids):
            target_id = self._highlight_ids[row]
            for hl in self.document.highlights:
                if hl.get("id") == target_id:
                    return hl
        if self.document.highlights:
            return self.document.highlights[-1]
        return None

    def extract_selected_quote(
        self,
        highlight_id: Optional[str] = None,
        fmt: Optional[str] = None,
        *,
        include_note: bool = False,
    ) -> str:
        """
        Formats the selected highlight into Markdown or LaTeX Quote + Citation
        and emits `quote_extracted(formatted_text)`.
        """
        hl = self._resolve_selected_highlight(highlight_id=highlight_id)
        if hl is None:
            return ""
        use_fmt = fmt if fmt is not None else self.cb_extract_format.currentText()
        formatted = self.document.format_highlight(hl, fmt=use_fmt, include_note=include_note)
        self.quote_extracted.emit(formatted)
        return formatted

    def delete_selected_highlight(self, highlight_id: Optional[str] = None) -> bool:
        """Deletes the selected (or specified) highlight and persists the change."""
        target_id = highlight_id
        if target_id is None:
            row = self.list_highlights.currentRow()
            if 0 <= row < len(self._highlight_ids):
                target_id = self._highlight_ids[row]
        if not target_id:
            return False
        deleted = self.document.delete_highlight(target_id)
        if deleted:
            self._persist_highlights()
            self._refresh_highlights_list()
        return deleted

    def apply_theme(self, theme_name: Any = "light", mode: Optional[str] = None) -> None:
        """
        Applies Light, Dark, or Book Sepia styling cleanly.
        Accepts either a theme name string (`"light"`, `"dark"`, `"sepia"`, `"Book Sepia"`)
        or legacy `(dark: bool, mode: Optional[str])` arguments.
        """
        if isinstance(theme_name, str):
            raw_mode = theme_name.strip().lower()
            if "sepia" in raw_mode:
                resolved = "sepia"
            elif "dark" in raw_mode:
                resolved = "dark"
            else:
                resolved = "light"
            self._theme_mode = normalize_theme_mode(mode=resolved)
        else:
            self._theme_mode = normalize_theme_mode(mode=mode, dark=bool(theme_name))
        self._is_dark_theme = self._theme_mode == "dark"
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)

        self.setStyleSheet(
            f"LocalPdfReaderWidget, QWidget {{ background-color: {t['bg']}; color: {t['text']}; }}"
        )
        viewer_css = (
            f"background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 6px;"
        )
        input_css = (
            f"background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 3px 6px;"
        )
        list_css = (
            f"QListWidget {{ background-color: {t['surface']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; }}"
            f"QListWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
        )
        btn_css = (
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 4px 10px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )
        primary_btn_css = (
            f"QPushButton {{ background-color: {t['accent']}; color: #ffffff; "
            f"border: 1px solid {t['accent_pressed']}; border-radius: 4px; padding: 4px 10px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {t['accent_hover']}; }}"
        )

        self.txt_page_view.setStyleSheet(viewer_css)
        self.lbl_page_image.setStyleSheet(viewer_css)
        self.list_highlights.setStyleSheet(list_css)
        for inp in (
            self.txt_search,
            self.txt_highlight_note,
            self.spin_page,
            self.cb_view_mode,
            self.cb_color,
            self.cb_extract_format,
        ):
            inp.setStyleSheet(input_css)
        for btn in (self.btn_prev, self.btn_next, self.btn_search, self.btn_delete_highlight):
            btn.setStyleSheet(btn_css)
        self.btn_add_highlight.setStyleSheet(primary_btn_css)
        self.btn_insert_quote.setStyleSheet(primary_btn_css)


_SAFE_OCR_LANG_RE = re.compile(r"^[A-Za-z0-9_+]{2,24}$")


def ocr_pdf_page_if_scanned(
    pdf_path: str,
    page_index: int = 0,
    *,
    lang: str = "eng",
    dpi: int = 200,
    timeout_sec: float = 30.0,
) -> Dict[str, Any]:
    """
    Optional 100% offline OCR hook for scanned PDF pages (0-indexed ``page_index``).
    - If the page already has embedded selectable text, returns it directly without calling OCR.
    - If page text is empty (scanned image), checks for local ``tesseract`` binary:
      * When installed, rasterizes the page locally (``pdftoppm`` or ``gs -dSAFER``) and runs
        ``tesseract <png> stdout -l <lang>`` with ``shell=False`` and bounded timeout.
      * When absent, degrades gracefully with clear offline installation guidance.
    """
    import math as _math
    if isinstance(page_index, bool) or page_index is None:
        idx = -1
    else:
        try:
            pf = float(page_index)
            idx = int(pf) if _math.isfinite(pf) else -1
        except (TypeError, ValueError, OverflowError):
            idx = -1
    if idx < 0:
        return {
            "ok": False,
            "ocr_used": False,
            "text": "",
            "page_index": idx,
            "engine": None,
            "tesseract_available": bool(shutil.which("tesseract")),
            "message": f"Invalid page_index: {page_index!r}. Expected finite 0-indexed page >= 0.",
        }
    if not pdf_path or not os.path.isfile(pdf_path):
        return {
            "ok": False,
            "ocr_used": False,
            "text": "",
            "page_index": idx,
            "engine": None,
            "tesseract_available": bool(shutil.which("tesseract")),
            "message": f"Local PDF file not found: {pdf_path!r}.",
        }

    doc = LocalPdfDocument(pdf_path)
    try:
        if doc.page_count > 0 and idx >= doc.page_count:
            return {
                "ok": False,
                "ocr_used": False,
                "text": "",
                "page_index": idx,
                "engine": None,
                "tesseract_available": bool(shutil.which("tesseract")),
                "message": f"page_index {idx} out of range (PDF has {doc.page_count} page(s)).",
            }

        existing = doc.get_page_text(idx + 1)
        if existing and existing.strip():
            return {
                "ok": True,
                "ocr_used": False,
                "text": existing,
                "page_index": idx,
                "engine": "native_text",
                "tesseract_available": bool(shutil.which("tesseract")),
                "message": "Page already contains embedded text; local OCR not needed.",
            }

        tesseract_bin = shutil.which("tesseract")
        if not tesseract_bin:
            return {
                "ok": False,
                "ocr_used": False,
                "text": "",
                "page_index": idx,
                "engine": None,
                "tesseract_available": False,
                "message": (
                    "Scanned PDF page detected (no embedded text), but local 'tesseract' OCR is not installed. "
                    "Install Tesseract OCR (Apache-2.0) in user-space (e.g., `micromamba install -c conda-forge tesseract`, "
                    "`brew install tesseract`, or the per-user Windows Tesseract installer — zero root/admin required) to enable 100% offline OCR."
                ),
            }

        img_path = doc.render_page_image(idx + 1, dpi=max(120, min(300, int(dpi or 200))))
        if not img_path:
            return {
                "ok": False,
                "ocr_used": False,
                "text": "",
                "page_index": idx,
                "engine": "tesseract",
                "tesseract_available": True,
                "message": (
                    "Local 'tesseract' is installed, but page rasterization requires local 'pdftoppm' "
                    "or Ghostscript ('gs') to render the scanned PDF page offline."
                ),
            }

        safe_lang = str(lang or "eng").strip()
        if not _SAFE_OCR_LANG_RE.match(safe_lang):
            safe_lang = "eng"

        try:
            tf = float(timeout_sec if timeout_sec is not None else 30.0)
            eff_timeout = max(5.0, min(300.0, tf)) if _math.isfinite(tf) else 30.0
        except (TypeError, ValueError, OverflowError):
            eff_timeout = 30.0
        proc = subprocess.run(
            [tesseract_bin, img_path, "stdout", "-l", safe_lang],
            capture_output=True,
            text=True,
            timeout=eff_timeout,
            shell=False,
            check=False,
        )
        if proc.returncode == 0:
            ocr_text = (proc.stdout or "").strip()
            return {
                "ok": True,
                "ocr_used": True,
                "text": ocr_text,
                "page_index": idx,
                "engine": "tesseract",
                "tesseract_available": True,
                "message": f"Offline Tesseract OCR completed for page {idx + 1}.",
            }
        err_snip = (proc.stderr or "").strip()[:240] or f"exit code {proc.returncode}"
        return {
            "ok": False,
            "ocr_used": True,
            "text": "",
            "page_index": idx,
            "engine": "tesseract",
            "tesseract_available": True,
            "message": f"Local Tesseract OCR failed on page {idx + 1}: {err_snip}",
        }
    except Exception as exc:
        log_suppressed(_logger, f"Offline PDF OCR failed on {pdf_path} page_index={idx}", exc)
        return {
            "ok": False,
            "ocr_used": False,
            "text": "",
            "page_index": idx,
            "engine": None,
            "tesseract_available": bool(shutil.which("tesseract")),
            "message": f"Offline PDF OCR error: {exc}",
        }
    finally:
        doc.cleanup_render_cache()


__all__ = [
    "VALID_HIGHLIGHT_COLORS",
    "HIGHLIGHT_COLOR_HEX",
    "format_highlight_quote",
    "ocr_pdf_page_if_scanned",
    "LocalPdfDocument",
    "LocalPdfReaderWidget",
]
