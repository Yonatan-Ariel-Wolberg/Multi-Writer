"""
Multi-Writer — StrataSQL: Offline Read-Only SQLite Browser & SQL Panel
==============================================================================
Module:       multi_writer.data_studio.sql_studio
Layer:        Data Studio — StrataSQL (`.sqlite`/`.db`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`sqlite3`, `pathlib`, `time`, `re`);
              optional LGPLv3 `PySide6` via `ui.qt_compat`; optional `duckdb`

Purpose:
    Provides StrataSQL's offline SQL workspace (`OfflineSqlEngine`,
    `SqlStudioPanel`) over external SQLite databases and in-memory
    `TabularDataset` tables, supporting JOINs, recursive CTEs, window
    functions, `EXPLAIN QUERY PLAN`, and optional read-only Parquet attachment.

Security & Rootless Invariants:
    - Strict read-only default: attaches external SQLite DBs via URI `?mode=ro`
      (with `immutable=1` fallback), `PRAGMA query_only = ON`, and a read-only
      SQLite authorizer so benchmark/clinical DBs can never be mutated unless
      explicitly unlocked (`read_only=False`).
    - Bounded execution: `set_progress_handler` enforces `timeout_sec` and
      `fetchmany(max_rows + 1)` caps memory footprint cleanly.

Key Exports:
    - `OfflineSqlEngine`, `SqlStudioPanel`, `attach_parquet_duckdb`
"""

from __future__ import annotations

import json
import math
import os
import pathlib
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..ui.qt_compat import QT_AVAILABLE, QtCore, QtGui, QtWidgets, Signal
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from .dataset import TabularDataLoader, TabularDataset
from .table_exporter import TableExporter
from .xlsx_export import XlsxExporter

_logger = get_logger("data_studio.sql_studio")

_SQLITE_RECURSIVE = getattr(sqlite3, "SQLITE_RECURSIVE", 33)
_READ_ONLY_PRAGMAS = frozenset({
    "table_info",
    "table_xinfo",
    "table_list",
    "database_list",
    "index_list",
    "index_info",
    "index_xinfo",
    "foreign_key_list",
    "compile_options",
    "collation_list",
    "function_list",
    "module_list",
    "pragma_list",
    "query_only",
})
_READ_ONLY_ALLOWED_ACTIONS = frozenset({
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    _SQLITE_RECURSIVE,
})
_IDENT_CLEAN_RE = re.compile(r"[^A-Za-z0-9_]+")
_SQLITE_INT64_MIN = -(1 << 63)
_SQLITE_INT64_MAX = (1 << 63) - 1
_MAX_SQLITE_BLOB_BYTES = 16 * 1024 * 1024  # 16 MiB cap against zeroblob/randomblob RAM DoS
_MAX_SQLITE_SIMPLE_PRINTF_BYTES = 8 * 1024 * 1024  # 8 MiB single-call printf/format ceiling on simple queries
_MAX_SQLITE_MULTI_GEN_PRINTF_BYTES = 4 * 1024 * 1024  # 4 MiB per-call ceiling when multiple generators or JSON mutators appear
_MAX_SQLITE_COMPLEX_PRINTF_BYTES = 1 * 1024 * 1024  # 1 MiB cap for printf/generators in CTE/GROUP BY/OVER/multi-FROM
_MAX_SQLITE_JOIN_GEN_CALL_BYTES = 256 * 1024  # 256 KiB single-call generator cap in multi-source + materializer queries
_MAX_SQLITE_VALUES_JOIN_GEN_CALL_BYTES = 64 * 1024  # 64 KiB cap for VALUES Cartesian + generator queries
_MAX_SQLITE_MAT_LITERAL_PARAM_BYTES = 64 * 1024  # 64 KiB cap for params/literals/generators in GROUP BY/OVER/ORDER BY/DISTINCT/RECURSIVE
_MAX_SQLITE_CONCAT_BUDGET_BYTES = 8 * 1024 * 1024  # 8 MiB projected OP_Concat peak allocation ceiling
_MAX_SQLITE_JSON_PRETTY_INDENT_CHARS = 16  # 16-char/byte indent cap for json_pretty()
_MAX_SQLITE_JSON_PRETTY_MAX_DEPTH = 64  # Max JSON nesting depth for json_pretty()
_MAX_SQLITE_FANOUT_TOTAL_BYTES = 4 * 1024 * 1024  # 4 MiB projected Cartesian fanout ceiling
_MAX_SQLITE_SELECT_PROJECTIONS = 64  # Max top-level comma-separated projection items per SELECT
_MAX_SQLITE_FUNC_CALLS = 64  # Max total SQL function / CAST calls per query
_MAX_SQLITE_PARAM_REFS = 64  # Max total bind-parameter placeholder references per query
_MAX_SQLITE_GROUP_BY_TERMS = 16  # Max top-level comma-separated terms in any GROUP BY clause
_MAX_SQLITE_SINGLE_SIMPLE_PARAM_BYTES = 1 * 1024 * 1024  # 1 MiB single-ref cap on simple queries
_MAX_SQLITE_SINGLE_PARAM_BYTES = 256 * 1024  # 256 KiB cap for repeated/complex params & SQL literals
_MAX_SQLITE_PER_PARAM_WEIGHTED_BYTES = 2 * 1024 * 1024  # 2 MiB max ref_count(p) * len(p) per param
_MAX_SQLITE_TOTAL_WEIGHTED_BYTES = 4 * 1024 * 1024  # 4 MiB max sum(ref_count(p) * len(p)) + total SQL literals
_MAX_SQLITE_MAT_ROW_BUDGET_BYTES = 2 * 1024 * 1024  # 2 MiB row-scaled cap for materializers over tables
_MAX_SQLITE_RECURSIVE_MAT_BYTES = 4 * 1024  # 4 KiB cap when WITH RECURSIVE combines with a secondary materializer
_MAX_SQLITE_RECURSIVE_STRICT_MAT_BYTES = 256  # 256 B cap when WITH RECURSIVE combines with UNION/GROUP BY/DISTINCT
_MAX_SQLITE_RECURSIVE_VM_TICKS = 1_500  # <= 5,000 ticks (300,000 VM ops at interval 200 -> <50 ms, <2 MiB, 0 spill)


def _safe_sqlite_zeroblob(n: Any, *, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> bytes:
    """Bounded replacement for SQLite built-in zeroblob(N) blocking >16 MiB RAM allocation DoS."""
    if isinstance(n, bool) or n is None:
        raise ValueError("zeroblob(N) requires an integer byte length.")
    try:
        size = int(n)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid zeroblob size: {n!r}") from exc
    if size <= 0:
        return b""
    if size > max_bytes:
        raise ValueError(
            f"zeroblob({size}) blocked: exceeds safe memory cap ({max_bytes} bytes)."
        )
    return bytes(size)


def _safe_sqlite_randomblob(n: Any, *, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> bytes:
    """Bounded replacement for SQLite built-in randomblob(N) blocking >16 MiB RAM allocation DoS."""
    if isinstance(n, bool) or n is None:
        raise ValueError("randomblob(N) requires an integer byte length.")
    try:
        size = int(n)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid randomblob size: {n!r}") from exc
    if size < 1:
        size = 1
    if size > max_bytes:
        raise ValueError(
            f"randomblob({size}) blocked: exceeds safe memory cap ({max_bytes} bytes)."
        )
    return os.urandom(size)
_PRINTF_TOKEN_RE = re.compile(
    r"%([\-+ 0#!,]*)(\*|\d+)?(?:\.(\*|\d+))?(?:ll|l|h|hh)?([diuoxXfFeEgGcspqQwz%])"
)


def _sqlite_val_to_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (bytes, bytearray)):
        return bytes(val).decode("utf-8", errors="replace")
    return str(val)


def _sqlite_val_to_int(val: Any) -> int:
    if val is None:
        return 0
    if isinstance(val, bool):
        return 1 if val else 0
    if isinstance(val, int):
        return val
    try:
        return int(val)
    except (ValueError, TypeError):
        try:
            fv = float(val)
            return int(fv) if math.isfinite(fv) else 0
        except (ValueError, TypeError, OverflowError):
            return 0


def _sqlite_val_to_float(val: Any) -> float:
    if val is None:
        return 0.0
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    try:
        fv = float(val)
        return fv if math.isfinite(fv) else 0.0
    except (ValueError, TypeError, OverflowError):
        return 0.0


def _utf8_byte_len(s: str) -> int:
    return len(s) if s.isascii() else len(s.encode("utf-8"))


_JSON_PLAIN_ESCAPE_RE = re.compile(r'["\\\x00-\x1f]')


def _fast_json_str(val: Any) -> Tuple[str, int]:
    """Serialize scalar to compact JSON and return ``(json_str, utf8_byte_len)`` with zero-copy ASCII fast path."""
    if isinstance(val, str):
        if val.isascii() and not _JSON_PLAIN_ESCAPE_RE.search(val):
            s = f'"{val}"'
            return s, len(s)
        s = json.dumps(val, ensure_ascii=False, separators=(",", ":"))
        return s, _utf8_byte_len(s)
    if val is None:
        return "null", 4
    if isinstance(val, bool):
        return ("true", 4) if val else ("false", 5)
    if isinstance(val, int):
        s = str(val)
        return s, len(s)
    if isinstance(val, float):
        if not math.isfinite(val):
            return "null", 4
        s = json.dumps(val, ensure_ascii=False, separators=(",", ":"))
        return s, len(s)
    s = json.dumps(val, ensure_ascii=False, separators=(",", ":"))
    return s, _utf8_byte_len(s)


def _safe_sqlite_printf(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite built-in printf()/format() blocking >16 MiB RAM allocation DoS."""
    if not args or args[0] is None:
        return None
    cap = max_bytes
    fmt = _sqlite_val_to_str(args[0])
    if _utf8_byte_len(fmt) > cap:
        raise ValueError(
            f"printf/format template blocked: exceeds safe memory cap ({cap} bytes)."
        )

    out: List[str] = []
    total_bytes = 0
    arg_idx = 1
    pos = 0
    n = len(fmt)

    def _next_arg() -> Any:
        nonlocal arg_idx
        if arg_idx < len(args):
            v = args[arg_idx]
            arg_idx += 1
            return v
        return None

    def _emit_piece(piece: str) -> None:
        nonlocal total_bytes
        pb = _utf8_byte_len(piece)
        total_bytes += pb
        if total_bytes > cap:
            raise ValueError(
                f"printf/format output blocked: exceeds safe memory cap ({cap} bytes)."
            )
        out.append(piece)

    while pos < n:
        pct = fmt.find("%", pos)
        if pct == -1:
            _emit_piece(fmt[pos:])
            break
        if pct > pos:
            _emit_piece(fmt[pos:pct])
        m = _PRINTF_TOKEN_RE.match(fmt, pct)
        if not m:
            _emit_piece("%")
            pos = pct + 1
            continue
        pos = m.end()
        flags, width_raw, prec_raw, spec = m.group(1), m.group(2), m.group(3), m.group(4)
        if spec == "%":
            _emit_piece("%")
            continue

        width: Optional[int] = None
        if width_raw == "*":
            width = _sqlite_val_to_int(_next_arg())
            if width < 0:
                flags = flags + "-"
                width = abs(width)
        elif width_raw is not None:
            width = int(width_raw)

        prec: Optional[int] = None
        if prec_raw == "*":
            raw_p = _sqlite_val_to_int(_next_arg())
            prec = max(0, raw_p)
        elif prec_raw is not None:
            prec = int(prec_raw)

        # Fail fast BEFORE allocating any formatted padding or decimal digits
        if width is not None and (width > cap or total_bytes + width > cap):
            raise ValueError(
                f"printf/format width ({width}) blocked: exceeds safe memory cap ({cap} bytes)."
            )
        if prec is not None and spec in ("f", "F", "e", "E", "g", "G", "d", "i", "u", "o", "x", "X", "c"):
            if prec > cap or total_bytes + prec > cap:
                raise ValueError(
                    f"printf/format precision ({prec}) blocked: exceeds safe memory cap ({cap} bytes)."
                )

        val = _next_arg()
        if spec in ("s", "z"):
            s_val = _sqlite_val_to_str(val)
            if prec is not None:
                s_val = s_val[:prec]
            if width is not None and len(s_val) < width:
                pad = " " * (width - len(s_val))
                s_val = (s_val + pad) if "-" in flags else (pad + s_val)
            _emit_piece(s_val)
        elif spec == "q":
            s_val = "(NULL)" if val is None else _sqlite_val_to_str(val).replace("'", "''")
            if prec is not None:
                s_val = s_val[:prec]
            _emit_piece(s_val)
        elif spec == "Q":
            s_val = "NULL" if val is None else ("'" + _sqlite_val_to_str(val).replace("'", "''") + "'")
            _emit_piece(s_val)
        elif spec == "w":
            s_val = "" if val is None else _sqlite_val_to_str(val).replace('"', '""')
            _emit_piece(s_val)
        elif spec == "c":
            s_raw = _sqlite_val_to_str(val)
            ch = s_raw[0] if s_raw else ""
            repeat = max(1, prec if prec is not None else (width if width is not None else 1))
            ch_bytes = len(ch.encode("utf-8"))
            if repeat * ch_bytes > cap or total_bytes + repeat * ch_bytes > cap:
                raise ValueError(
                    f"printf/format %c expansion blocked: exceeds safe memory cap ({cap} bytes)."
                )
            _emit_piece(ch * repeat)
        elif spec in ("d", "i", "u", "o", "x", "X", "p"):
            iv = _sqlite_val_to_int(val)
            if spec == "u" and iv < 0:
                iv = iv & 0xFFFFFFFFFFFFFFFF
            if spec == "p":
                py_spec = "X"
                iv = iv & 0xFFFFFFFFFFFFFFFF
            elif spec == "u":
                py_spec = "d"
            else:
                py_spec = spec
            if "," in flags and py_spec in ("d", "i"):
                piece = f"{iv:,d}"
                if width is not None and len(piece) < width:
                    pad_ch = "0" if ("0" in flags and "-" not in flags) else " "
                    pad = pad_ch * (width - len(piece))
                    piece = (piece + pad) if "-" in flags else (pad + piece)
                _emit_piece(piece)
            else:
                clean_flags = "".join(c for c in flags if c in "-+ 0#")
                w_part = str(width) if width is not None else ""
                p_part = f".{prec}" if prec is not None else ""
                _emit_piece((f"%{clean_flags}{w_part}{p_part}{py_spec}") % iv)
        elif spec in ("f", "F", "e", "E", "g", "G"):
            fv = _sqlite_val_to_float(val)
            if prec is not None and prec > 1000:
                raise ValueError(
                    f"printf/format float precision ({prec}) blocked: exceeds safe cap."
                )
            clean_flags = "".join(c for c in flags if c in "-+ 0#")
            w_part = str(width) if width is not None else ""
            p_part = f".{prec}" if prec is not None else ""
            _emit_piece((f"%{clean_flags}{w_part}{p_part}{spec}") % fv)
        else:
            _emit_piece("%" + spec)

    return "".join(out)


def _safe_sqlite_concat(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> str:
    """Bounded replacement for SQLite 3.44+ built-in concat(...) enforcing safe memory caps."""
    if not args:
        raise ValueError("concat() requires at least 1 argument.")
    parts: List[str] = []
    total_bytes = 0
    for val in args:
        if val is None:
            continue
        s = _sqlite_val_to_str(val)
        total_bytes += _utf8_byte_len(s)
        if total_bytes > max_bytes:
            raise ValueError(
                f"concat() output blocked: exceeds safe memory cap ({max_bytes} bytes)."
            )
        parts.append(s)
    return "".join(parts)


def _safe_sqlite_concat_ws(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite 3.44+ built-in concat_ws(SEP, ...) enforcing safe memory caps."""
    if len(args) < 2:
        raise ValueError("concat_ws() requires at least 2 arguments.")
    if args[0] is None:
        return None
    sep = _sqlite_val_to_str(args[0])
    sep_bytes = _utf8_byte_len(sep)
    parts: List[str] = []
    total_bytes = 0
    for val in args[1:]:
        if val is None:
            continue
        s = _sqlite_val_to_str(val)
        added = _utf8_byte_len(s) + (sep_bytes if parts else 0)
        total_bytes += added
        if total_bytes > max_bytes:
            raise ValueError(
                f"concat_ws() output blocked: exceeds safe memory cap ({max_bytes} bytes)."
            )
        parts.append(s)
    return sep.join(parts)


def _safe_sqlite_replace(src: Any, old: Any, new: Any, *, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite built-in replace(X, Y, Z) blocking >16 MiB expansion DoS."""
    if src is None or old is None or new is None:
        return None
    src_s = _sqlite_val_to_str(src)
    old_s = _sqlite_val_to_str(old)
    new_s = _sqlite_val_to_str(new)
    src_bytes = _utf8_byte_len(src_s)
    if src_bytes > max_bytes:
        raise ValueError(
            f"replace() input blocked: exceeds safe memory cap ({max_bytes} bytes)."
        )
    if not old_s:
        return src_s
    count = src_s.count(old_s)
    if count == 0:
        return src_s
    old_bytes = _utf8_byte_len(old_s)
    new_bytes = _utf8_byte_len(new_s)
    projected = src_bytes + count * (new_bytes - old_bytes)
    if projected > max_bytes:
        raise ValueError(
            f"replace() output ({projected} bytes) blocked: exceeds safe memory cap ({max_bytes} bytes)."
        )
    return src_s.replace(old_s, new_s)


class _BoundedGroupConcat:
    """Bounded SQLite aggregate override for group_concat(X[, Y]) enforcing a 16 MiB cap."""

    _charge_cb = None
    _remaining_cb = None

    def __init__(self) -> None:
        self._parts: List[str] = []
        self._total_bytes: int = 0

    def step(self, val: Any, sep: Any = ",") -> None:
        if val is None:
            return
        val_s = _sqlite_val_to_str(val)
        sep_s = "" if sep is None else _sqlite_val_to_str(sep)
        added = _utf8_byte_len(val_s) + (_utf8_byte_len(sep_s) if self._parts else 0)
        if self._remaining_cb is not None and added > self._remaining_cb():
            raise ValueError(
                f"group_concat() output blocked: exceeds safe memory cap ({_MAX_SQLITE_BLOB_BYTES} bytes)."
            )
        self._total_bytes += added
        if self._total_bytes > _MAX_SQLITE_BLOB_BYTES:
            raise ValueError(
                f"group_concat() output blocked: exceeds safe memory cap ({_MAX_SQLITE_BLOB_BYTES} bytes)."
            )
        if self._charge_cb is not None:
            self._charge_cb(added, "group_concat()")
        if self._parts and sep_s:
            self._parts.append(sep_s)
        self._parts.append(val_s)

    def finalize(self) -> Optional[str]:
        return "".join(self._parts) if self._parts else None


def _safe_sqlite_hex(val: Any, *, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> str:
    """Bounded replacement for SQLite built-in hex(X) blocking >16 MiB RAM allocation DoS."""
    if val is None:
        return ""
    if isinstance(val, (bytes, bytearray, memoryview)):
        raw = bytes(val)
    else:
        raw = str(val).encode("utf-8")
    projected = len(raw) * 2
    if projected > max_bytes:
        raise ValueError(
            f"hex() output ({projected} bytes) blocked: exceeds safe memory cap ({max_bytes} bytes)."
        )
    return raw.hex().upper()


def _safe_sqlite_quote(val: Any, *, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> str:
    """Bounded replacement for SQLite built-in quote(X) blocking >16 MiB quote-doubling RAM DoS."""
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if not math.isfinite(val):
            return "NULL"
        return repr(val)
    if isinstance(val, (bytes, bytearray, memoryview)):
        raw = bytes(val)
        projected = len(raw) * 2 + 3
        if projected > max_bytes:
            raise ValueError(
                f"quote() output ({projected} bytes) blocked: exceeds safe memory cap ({max_bytes} bytes)."
            )
        return "X'" + raw.hex().upper() + "'"
    s = str(val)
    s_bytes = _utf8_byte_len(s)
    sq_count = s.count("'")
    projected = s_bytes + sq_count + 2
    if projected > max_bytes:
        raise ValueError(
            f"quote() output ({projected} bytes) blocked: exceeds safe memory cap ({max_bytes} bytes)."
        )
    return "'" + s.replace("'", "''") + "'"


class _BoundedJsonGroupArray:
    """Bounded SQLite aggregate override for json_group_array(X) / jsonb_group_array(X) enforcing a 16 MiB cap."""

    _charge_cb = None
    _remaining_cb = None
    _label = "json_group_array()"

    def __init__(self) -> None:
        self._items: List[str] = []
        self._total_bytes: int = 2  # "[]"

    def step(self, val: Any) -> None:
        if isinstance(val, (bytes, bytearray, memoryview)):
            raise ValueError("JSON cannot hold BLOB values.")
        if isinstance(val, str):
            raw_len = _utf8_byte_len(val)
            rem = self._remaining_cb() if self._remaining_cb is not None else _MAX_SQLITE_BLOB_BYTES
            if self._total_bytes + raw_len + 3 > _MAX_SQLITE_BLOB_BYTES or raw_len + 3 > rem:
                raise ValueError(
                    f"{self._label} output blocked: exceeds safe memory cap ({_MAX_SQLITE_BLOB_BYTES} bytes)."
                )
        encoded, enc_len = _fast_json_str(val)
        added = enc_len + (1 if self._items else 0)
        self._total_bytes += added
        if self._total_bytes > _MAX_SQLITE_BLOB_BYTES:
            raise ValueError(
                f"{self._label} output blocked: exceeds safe memory cap ({_MAX_SQLITE_BLOB_BYTES} bytes)."
            )
        if self._charge_cb is not None:
            self._charge_cb(added, self._label)
        self._items.append(encoded)

    def finalize(self) -> str:
        return "[" + ",".join(self._items) + "]"


class _BoundedJsonGroupObject:
    """Bounded SQLite aggregate override for json_group_object(K, V) / jsonb_group_object(K, V) enforcing a 16 MiB cap."""

    _charge_cb = None
    _remaining_cb = None
    _label = "json_group_object()"

    def __init__(self) -> None:
        self._entries: List[str] = []
        self._total_bytes: int = 2  # "{}"

    def step(self, key: Any, val: Any) -> None:
        if isinstance(key, (bytes, bytearray, memoryview)) or isinstance(val, (bytes, bytearray, memoryview)):
            raise ValueError("JSON cannot hold BLOB values.")
        key_s = "" if key is None else str(key)
        key_raw_len = _utf8_byte_len(key_s)
        val_raw_len = _utf8_byte_len(val) if isinstance(val, str) else 0
        rem = self._remaining_cb() if self._remaining_cb is not None else _MAX_SQLITE_BLOB_BYTES
        if (
            self._total_bytes + key_raw_len + val_raw_len + 4 > _MAX_SQLITE_BLOB_BYTES
            or key_raw_len + val_raw_len + 4 > rem
        ):
            raise ValueError(
                f"{self._label} output blocked: exceeds safe memory cap ({_MAX_SQLITE_BLOB_BYTES} bytes)."
            )
        enc_k, k_len = _fast_json_str(key_s)
        enc_v, v_len = _fast_json_str(val)
        added = k_len + 1 + v_len + (1 if self._entries else 0)
        self._total_bytes += added
        if self._total_bytes > _MAX_SQLITE_BLOB_BYTES:
            raise ValueError(
                f"{self._label} output blocked: exceeds safe memory cap ({_MAX_SQLITE_BLOB_BYTES} bytes)."
            )
        if self._charge_cb is not None:
            self._charge_cb(added, self._label)
        self._entries.append(f"{enc_k}:{enc_v}")

    def finalize(self) -> str:
        return "{" + ",".join(self._entries) + "}"


def _safe_sqlite_json_quote(val: Any, *, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> str:
    """Bounded replacement for SQLite built-in json_quote(X) blocking >16 MiB escape-doubling DoS."""
    if isinstance(val, (bytes, bytearray, memoryview)):
        raise ValueError("JSON cannot hold BLOB values.")
    if isinstance(val, str):
        raw_len = _utf8_byte_len(val)
        esc_count = val.count('"') + val.count("\\")
        if raw_len + esc_count + 2 > max_bytes:
            raise ValueError(
                f"json_quote() output blocked: exceeds safe memory cap ({max_bytes} bytes)."
            )
    out, out_len = _fast_json_str(val)
    if out_len > max_bytes:
        raise ValueError(
            f"json_quote() output blocked: exceeds safe memory cap ({max_bytes} bytes)."
        )
    return out


def _safe_sqlite_json_array(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> str:
    """Bounded replacement for SQLite built-in json_array(...) enforcing a 16 MiB cap."""
    items: List[str] = []
    total_bytes = 2  # "[]"
    for val in args:
        if isinstance(val, (bytes, bytearray, memoryview)):
            raise ValueError("JSON cannot hold BLOB values.")
        if isinstance(val, str):
            raw_len = _utf8_byte_len(val)
            if total_bytes + raw_len + 3 > max_bytes:
                raise ValueError(
                    f"json_array() output blocked: exceeds safe memory cap ({max_bytes} bytes)."
                )
        encoded, enc_len = _fast_json_str(val)
        total_bytes += enc_len + (1 if items else 0)
        if total_bytes > max_bytes:
            raise ValueError(
                f"json_array() output blocked: exceeds safe memory cap ({max_bytes} bytes)."
            )
        items.append(encoded)
    return "[" + ",".join(items) + "]"


def _safe_sqlite_json_object(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> str:
    """Bounded replacement for SQLite built-in json_object(k1, v1, ...) enforcing a 16 MiB cap."""
    if len(args) % 2 != 0:
        raise ValueError("json_object() requires an even number of arguments.")
    entries: List[str] = []
    total_bytes = 2  # "{}"
    for idx in range(0, len(args), 2):
        key = args[idx]
        val = args[idx + 1]
        if key is None or isinstance(key, (bytes, bytearray, memoryview)):
            raise ValueError("json_object() labels must be TEXT.")
        if isinstance(val, (bytes, bytearray, memoryview)):
            raise ValueError("JSON cannot hold BLOB values.")
        key_s = str(key)
        key_raw_len = _utf8_byte_len(key_s)
        val_raw_len = _utf8_byte_len(val) if isinstance(val, str) else 0
        if total_bytes + key_raw_len + val_raw_len + 4 > max_bytes:
            raise ValueError(
                f"json_object() output blocked: exceeds safe memory cap ({max_bytes} bytes)."
            )
        enc_k, k_len = _fast_json_str(key_s)
        enc_v, v_len = _fast_json_str(val)
        total_bytes += k_len + 1 + v_len + (1 if entries else 0)
        if total_bytes > max_bytes:
            raise ValueError(
                f"json_object() output blocked: exceeds safe memory cap ({max_bytes} bytes)."
            )
        entries.append(f"{enc_k}:{enc_v}")
    return "{" + ",".join(entries) + "}"


_JSON_ARG_UNSET = object()
_MAX_SQL_CTE_DEFS = 6
_MAX_SQL_CTE_SELF_JOIN_STAGES = 3
_MAX_SQL_CTE_SELF_JOIN_FANOUT = 16


def _estimate_json_bytes(obj: Any, limit: int) -> int:
    """Iteratively estimate compact UTF-8 JSON serialized byte size, failing fast if > limit."""
    total = 0
    stack: List[Any] = [obj]
    while stack:
        cur = stack.pop()
        if cur is None:
            total += 4
        elif isinstance(cur, bool):
            total += 4 if cur else 5
        elif isinstance(cur, int):
            total += len(str(cur))
        elif isinstance(cur, float):
            total += 4 if not math.isfinite(cur) else len(repr(cur))
        elif isinstance(cur, str):
            raw_len = _utf8_byte_len(cur)
            esc = cur.count('"') + cur.count("\\")
            total += raw_len + esc + 2
        elif isinstance(cur, list):
            total += 2 + max(0, len(cur) - 1)
            stack.extend(cur)
        elif isinstance(cur, dict):
            total += 2 + max(0, len(cur) - 1) + len(cur)
            for k, v in cur.items():
                ks = str(k)
                total += _utf8_byte_len(ks) + ks.count('"') + ks.count("\\") + 2
                stack.append(v)
        else:
            s = str(cur)
            total += _utf8_byte_len(s) + 2
        if total > limit:
            raise ValueError(
                f"JSON output blocked: projected size exceeds safe memory cap ({limit} bytes)."
            )
    return total


def _sqlite_json_parse_path(path: Any) -> List[Tuple[str, Any]]:
    """Parse an SQLite JSON1 path expression ($, $.key, $.\"k\", $[0], $[#], $[#-1])."""
    if not isinstance(path, str) or not path.startswith("$"):
        raise ValueError(f"bad JSON path: {path!r}")
    steps: List[Tuple[str, Any]] = []
    i = 1
    n = len(path)
    while i < n:
        ch = path[i]
        if ch == ".":
            i += 1
            if i >= n:
                raise ValueError(f"bad JSON path: {path!r}")
            if path[i] == '"':
                i += 1
                buf: List[str] = []
                closed = False
                while i < n:
                    c = path[i]
                    if c == "\\" and i + 1 < n:
                        buf.append(path[i + 1])
                        i += 2
                        continue
                    if c == '"':
                        i += 1
                        closed = True
                        break
                    buf.append(c)
                    i += 1
                if not closed:
                    raise ValueError(f"bad JSON path: {path!r}")
                steps.append(("key", "".join(buf)))
            else:
                start = i
                while i < n and path[i] not in ".[":
                    i += 1
                if i == start:
                    raise ValueError(f"bad JSON path: {path!r}")
                steps.append(("key", path[start:i]))
        elif ch == "[":
            close = path.find("]", i + 1)
            if close == -1:
                raise ValueError(f"bad JSON path: {path!r}")
            inner = path[i + 1 : close]
            i = close + 1
            if inner == "#":
                steps.append(("append", None))
            elif inner.startswith("#-") and inner[2:].isdigit():
                steps.append(("ridx", int(inner[2:])))
            elif inner.isdigit():
                steps.append(("idx", int(inner)))
            else:
                raise ValueError(f"bad JSON path: {path!r}")
        else:
            raise ValueError(f"bad JSON path: {path!r}")
    return steps


def _sqlite_json_decode_doc(doc: Any, label: str, max_bytes: int) -> Any:
    if isinstance(doc, (bytes, bytearray, memoryview)):
        raise ValueError("JSON cannot hold BLOB values.")
    s = str(doc)
    if _utf8_byte_len(s) > max_bytes:
        raise ValueError(f"{label} input blocked: exceeds safe memory cap ({max_bytes} bytes).")
    try:
        return json.loads(s)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError(f"malformed JSON in {label}: {exc}") from exc


def _sqlite_json_check_val(val: Any, label: str, max_bytes: int) -> Any:
    if isinstance(val, (bytes, bytearray, memoryview)):
        raise ValueError("JSON cannot hold BLOB values.")
    if isinstance(val, str):
        if _utf8_byte_len(val) > max_bytes:
            raise ValueError(f"{label} value blocked: exceeds safe memory cap ({max_bytes} bytes).")
        return val
    if isinstance(val, float) and not math.isfinite(val):
        return None
    return val


def _sqlite_json_mutate(mode: str, *args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    label = f"json_{mode}()"
    if not args or (len(args) - 1) % 2 != 0:
        raise ValueError(f"{label} requires a JSON document followed by (path, value) pairs.")
    if args[0] is None:
        return None
    root = _sqlite_json_decode_doc(args[0], label, max_bytes)
    for idx in range(1, len(args), 2):
        raw_path = args[idx]
        raw_val = _sqlite_json_check_val(args[idx + 1], label, max_bytes)
        if raw_path is None:
            continue
        steps = _sqlite_json_parse_path(raw_path)
        if not steps:
            if mode in ("set", "replace"):
                root = raw_val
            _estimate_json_bytes(root, max_bytes)
            continue
        cur = root
        valid_parent = True
        for kind, key in steps[:-1]:
            if kind == "key" and isinstance(cur, dict) and key in cur:
                cur = cur[key]
            elif kind == "idx" and isinstance(cur, list) and 0 <= key < len(cur):
                cur = cur[key]
            elif kind == "ridx" and isinstance(cur, list) and 0 < key <= len(cur):
                cur = cur[len(cur) - key]
            else:
                valid_parent = False
                break
        if valid_parent:
            last_kind, last_key = steps[-1]
            if last_kind == "key" and isinstance(cur, dict):
                exists = last_key in cur
                if mode == "set" or (mode == "insert" and not exists) or (mode == "replace" and exists):
                    cur[last_key] = raw_val
            elif isinstance(cur, list):
                if last_kind == "append":
                    if mode in ("set", "insert"):
                        cur.append(raw_val)
                else:
                    target_i = (len(cur) - last_key) if last_kind == "ridx" else last_key
                    if 0 <= target_i < len(cur):
                        if mode in ("set", "replace"):
                            cur[target_i] = raw_val
        _estimate_json_bytes(root, max_bytes)
    _estimate_json_bytes(root, max_bytes)
    out = json.dumps(root, ensure_ascii=False, separators=(",", ":"))
    if _utf8_byte_len(out) > max_bytes:
        raise ValueError(f"{label} output blocked: exceeds safe memory cap ({max_bytes} bytes).")
    return out


def _safe_sqlite_json_set(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite built-in json_set(X, P, V, ...) enforcing a 16 MiB cap."""
    return _sqlite_json_mutate("set", *args, max_bytes=max_bytes)


def _safe_sqlite_json_insert(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite built-in json_insert(X, P, V, ...) enforcing a 16 MiB cap."""
    return _sqlite_json_mutate("insert", *args, max_bytes=max_bytes)


def _safe_sqlite_json_replace(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite built-in json_replace(X, P, V, ...) enforcing a 16 MiB cap."""
    return _sqlite_json_mutate("replace", *args, max_bytes=max_bytes)


def _safe_sqlite_json_remove(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite built-in json_remove(X, P1, ...) enforcing a 16 MiB cap."""
    if not args:
        raise ValueError("json_remove() requires at least 1 argument.")
    if args[0] is None:
        return None
    root = _sqlite_json_decode_doc(args[0], "json_remove()", max_bytes)
    for raw_path in args[1:]:
        if raw_path is None:
            return None
        steps = _sqlite_json_parse_path(raw_path)
        if not steps:
            return None
        cur = root
        valid_parent = True
        for kind, key in steps[:-1]:
            if kind == "key" and isinstance(cur, dict) and key in cur:
                cur = cur[key]
            elif kind == "idx" and isinstance(cur, list) and 0 <= key < len(cur):
                cur = cur[key]
            elif kind == "ridx" and isinstance(cur, list) and 0 < key <= len(cur):
                cur = cur[len(cur) - key]
            else:
                valid_parent = False
                break
        if valid_parent:
            last_kind, last_key = steps[-1]
            if last_kind == "key" and isinstance(cur, dict):
                cur.pop(last_key, None)
            elif isinstance(cur, list) and last_kind in ("idx", "ridx"):
                target_i = (len(cur) - last_key) if last_kind == "ridx" else last_key
                if 0 <= target_i < len(cur):
                    del cur[target_i]
    _estimate_json_bytes(root, max_bytes)
    out = json.dumps(root, ensure_ascii=False, separators=(",", ":"))
    if _utf8_byte_len(out) > max_bytes:
        raise ValueError(f"json_remove() output blocked: exceeds safe memory cap ({max_bytes} bytes).")
    return out


def _safe_sqlite_json_patch(target: Any, patch: Any, *, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded RFC 7396 merge-patch replacement for SQLite built-in json_patch(T, P) enforcing a 16 MiB cap."""
    if target is None or patch is None:
        return None
    t_obj = _sqlite_json_decode_doc(target, "json_patch()", max_bytes)
    p_obj = _sqlite_json_decode_doc(patch, "json_patch()", max_bytes)

    def _merge(t: Any, p: Any, depth: int) -> Any:
        if depth > 128:
            raise ValueError("json_patch() nesting depth exceeds safe cap (128).")
        if not isinstance(p, dict):
            return p
        base = dict(t) if isinstance(t, dict) else {}
        for k, v in p.items():
            if v is None:
                base.pop(k, None)
            else:
                base[k] = _merge(base.get(k), v, depth + 1)
        return base

    merged = _merge(t_obj, p_obj, 0)
    _estimate_json_bytes(merged, max_bytes)
    out = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
    if _utf8_byte_len(out) > max_bytes:
        raise ValueError(f"json_patch() output blocked: exceeds safe memory cap ({max_bytes} bytes).")
    return out


def _safe_sqlite_json_array_length(
    doc: Any,
    path: Any = _JSON_ARG_UNSET,
    *,
    max_bytes: int = _MAX_SQLITE_BLOB_BYTES,
) -> Optional[int]:
    """Bounded replacement for SQLite built-in json_array_length(X[, P]) enforcing a 16 MiB cap."""
    if doc is None:
        return None
    root = _sqlite_json_decode_doc(doc, "json_array_length()", max_bytes)
    if path is _JSON_ARG_UNSET:
        target = root
    else:
        if path is None:
            return None
        steps = _sqlite_json_parse_path(path)
        cur = root
        for kind, key in steps:
            if kind == "key" and isinstance(cur, dict) and key in cur:
                cur = cur[key]
            elif kind == "idx" and isinstance(cur, list) and 0 <= key < len(cur):
                cur = cur[key]
            elif kind == "ridx" and isinstance(cur, list) and 0 < key <= len(cur):
                cur = cur[len(cur) - key]
            else:
                return None
        target = cur
    return len(target) if isinstance(target, list) else 0


def _safe_sqlite_jsonb(val: Any, *, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite 3.45+ built-in jsonb(X) enforcing a 16 MiB cap."""
    if val is None:
        return None
    root = _sqlite_json_decode_doc(val, "jsonb()", max_bytes)
    _estimate_json_bytes(root, max_bytes)
    out = json.dumps(root, ensure_ascii=False, separators=(",", ":"))
    if _utf8_byte_len(out) > max_bytes:
        raise ValueError(f"jsonb() output blocked: exceeds safe memory cap ({max_bytes} bytes).")
    return out


_JSON_DEPTH_TOKEN_RE = re.compile(r'["\[\]{}]')


def _check_json_raw_depth(raw_json: str, max_depth: int, label: str) -> None:
    """C-accelerated linear raw JSON bracket/brace nesting depth guard run BEFORE json.loads."""
    depth = 0
    pos = 0
    n = len(raw_json)
    search = _JSON_DEPTH_TOKEN_RE.search
    find = raw_json.find
    while pos < n:
        m = search(raw_json, pos)
        if m is None:
            break
        ch = m.group(0)
        idx = m.start()
        if ch == '"':
            cur = idx + 1
            while cur < n:
                q = find('"', cur)
                if q == -1:
                    return
                bs = 0
                k = q - 1
                while k > idx and raw_json[k] == "\\":
                    bs += 1
                    k -= 1
                if bs % 2 == 0:
                    pos = q + 1
                    break
                cur = q + 1
            else:
                return
            continue
        if ch in ("[", "{"):
            depth += 1
            if depth > max_depth:
                raise ValueError(
                    f"{label} nesting depth ({depth}) blocked: exceeds safe cap ({max_depth})."
                )
        elif depth > 0:
            depth -= 1
        pos = idx + 1


def _estimate_json_pretty_bytes(
    node: Any,
    indent_len: int,
    depth: int = 0,
    *,
    limit: int = _MAX_SQLITE_BLOB_BYTES,
    max_depth: int = _MAX_SQLITE_JSON_PRETTY_MAX_DEPTH,
) -> int:
    """Iteratively estimate pretty-printed UTF-8 JSON size accounting for ``(depth * indent_len + 2)`` per element."""
    total = 0
    stack: List[Tuple[Any, int]] = [(node, depth)]
    while stack:
        cur, d = stack.pop()
        if d > max_depth:
            raise ValueError(
                f"json_pretty() nesting depth ({d}) blocked: exceeds safe cap ({max_depth})."
            )
        if cur is None:
            total += 4
        elif isinstance(cur, bool):
            total += 4 if cur else 5
        elif isinstance(cur, int):
            total += len(str(cur))
        elif isinstance(cur, float):
            total += 4 if not math.isfinite(cur) else len(repr(cur))
        elif isinstance(cur, str):
            raw_len = _utf8_byte_len(cur)
            esc = cur.count('"') + cur.count("\\")
            total += raw_len + esc + 2
        elif isinstance(cur, list):
            n_items = len(cur)
            if n_items == 0:
                total += 2
            else:
                child_d = d + 1
                if child_d > max_depth:
                    raise ValueError(
                        f"json_pretty() nesting depth ({child_d}) blocked: exceeds safe cap ({max_depth})."
                    )
                # Container brackets + closing newline/indent + per-element (child_d * indent_len + 2)
                total += 3 + d * indent_len + n_items * (child_d * indent_len + 2)
                if total > limit:
                    raise ValueError(
                        f"json_pretty() output blocked: projected pretty size ({total} bytes) "
                        f"exceeds safe memory cap ({limit} bytes)."
                    )
                for item in cur:
                    stack.append((item, child_d))
        elif isinstance(cur, dict):
            n_items = len(cur)
            if n_items == 0:
                total += 2
            else:
                child_d = d + 1
                if child_d > max_depth:
                    raise ValueError(
                        f"json_pretty() nesting depth ({child_d}) blocked: exceeds safe cap ({max_depth})."
                    )
                # Container braces + closing newline/indent + per-entry (child_d * indent_len + 4)
                total += 3 + d * indent_len + n_items * (child_d * indent_len + 4)
                if total > limit:
                    raise ValueError(
                        f"json_pretty() output blocked: projected pretty size ({total} bytes) "
                        f"exceeds safe memory cap ({limit} bytes)."
                    )
                for k, v in cur.items():
                    ks = str(k)
                    total += _utf8_byte_len(ks) + ks.count('"') + ks.count("\\") + 2
                    if total > limit:
                        raise ValueError(
                            f"json_pretty() output blocked: projected pretty size ({total} bytes) "
                            f"exceeds safe memory cap ({limit} bytes)."
                        )
                    stack.append((v, child_d))
        else:
            s = str(cur)
            total += _utf8_byte_len(s) + 2
        if total > limit:
            raise ValueError(
                f"json_pretty() output blocked: projected pretty size ({total} bytes) "
                f"exceeds safe memory cap ({limit} bytes)."
            )
    return total


def _safe_sqlite_json_pretty(*args: Any, max_bytes: int = _MAX_SQLITE_BLOB_BYTES) -> Optional[str]:
    """Bounded replacement for SQLite 3.46+ built-in json_pretty(X[, INDENT]) enforcing depth, indent, & pre-alloc caps."""
    if not args or len(args) > 2:
        raise ValueError("json_pretty() requires 1 or 2 arguments.")
    if args[0] is None:
        return None
    indent_s = "    "
    if len(args) == 2 and args[1] is not None:
        indent_s = _sqlite_val_to_str(args[1])
        if (
            len(indent_s) > _MAX_SQLITE_JSON_PRETTY_INDENT_CHARS
            or _utf8_byte_len(indent_s) > _MAX_SQLITE_JSON_PRETTY_INDENT_CHARS
        ):
            raise ValueError(
                f"json_pretty() indent string blocked: exceeds safe cap ({_MAX_SQLITE_JSON_PRETTY_INDENT_CHARS} chars)."
            )
    if isinstance(args[0], (bytes, bytearray, memoryview)):
        raise ValueError("JSON cannot hold BLOB values.")
    raw_doc = str(args[0])
    eff_limit = min(max_bytes, _MAX_SQLITE_BLOB_BYTES)
    if _utf8_byte_len(raw_doc) > eff_limit:
        raise ValueError(f"json_pretty() input blocked: exceeds safe memory cap ({eff_limit} bytes).")
    _check_json_raw_depth(raw_doc, _MAX_SQLITE_JSON_PRETTY_MAX_DEPTH, "json_pretty()")
    root = _sqlite_json_decode_doc(raw_doc, "json_pretty()", eff_limit)
    _estimate_json_pretty_bytes(
        root,
        _utf8_byte_len(indent_s),
        depth=0,
        limit=eff_limit,
        max_depth=_MAX_SQLITE_JSON_PRETTY_MAX_DEPTH,
    )
    out = json.dumps(root, ensure_ascii=False, indent=indent_s)
    if _utf8_byte_len(out) > eff_limit:
        raise ValueError(f"json_pretty() output blocked: exceeds safe memory cap ({eff_limit} bytes).")
    return out


_SQL_KEYWORDS_NO_COL = frozenset({
    "select", "from", "where", "and", "or", "not", "in", "is", "null", "as",
    "case", "when", "then", "else", "end", "cast", "distinct", "all", "union",
    "join", "left", "right", "inner", "outer", "cross", "on", "using", "group",
    "order", "by", "having", "limit", "offset", "true", "false", "between",
    "like", "glob", "collate", "escape", "exists", "over", "partition", "rows",
    "range", "groups", "with", "recursive", "values", "materialized", "natural",
    "intersect", "except", "asc", "desc", "nulls", "first", "last",
})
_SQL_AMP_GENERATOR_RE = re.compile(
    r"\b(?:zeroblob|randomblob|hex|quote|printf|format|replace|json_quote|"
    r"json_array|json_object|json_insert|json_set|json_replace|json_patch|json_remove|json_pretty|"
    r"jsonb|jsonb_array|jsonb_object|jsonb_insert|jsonb_set|jsonb_replace|jsonb_patch|jsonb_remove|"
    r"group_concat|json_group_array|json_group_object|jsonb_group_array|jsonb_group_object)\s*\(",
    re.IGNORECASE,
)
_SQL_RECURSIVE_AMP_FN_RE = re.compile(
    r"\b(?:zeroblob|randomblob|hex|quote|printf|format|replace|json_quote|"
    r"json_array|json_object|json_insert|json_set|json_replace|json_patch|json_remove|json_pretty|"
    r"jsonb|jsonb_array|jsonb_object|jsonb_insert|jsonb_set|jsonb_replace|jsonb_patch|jsonb_remove|"
    r"char|unicode|group_concat|json_group_array|json_group_object|jsonb_group_array|jsonb_group_object)\s*\(",
    re.IGNORECASE,
)
_SQL_REPEAT_AMP_OP_RE = re.compile(
    r"\|\||\b(?:concat|concat_ws|json_array|json_object|json_insert|json_set|"
    r"json_replace|json_patch|json_remove|json_pretty|"
    r"jsonb|jsonb_array|jsonb_object|jsonb_insert|jsonb_set|jsonb_replace|jsonb_patch|jsonb_remove|"
    r"replace|printf|format|group_concat|json_group_array|json_group_object|"
    r"jsonb_group_array|jsonb_group_object)\s*\(",
    re.IGNORECASE,
)
_SQL_SUBSTR_FN_RE = re.compile(r"\bsubstr(?:ing)?\s*\(", re.IGNORECASE)
# Strictly bounded scalar numeric printf/format (e.g. printf('%.4f', col)): literal format
# string containing ONLY numeric specifiers (no %s/%c/%q/%Q/*) and width <= 16 cannot amplify strings.
_SQL_SAFE_SCALAR_NUM_PRINTF_RE = re.compile(
    r"\b(?:printf|format)\s*\(\s*'(?:[^'%\\]|%%|%[-+ #0]?(?:[1-9]|1[0-6])?(?:\.[0-9]{1,2})?[diufFeEgGxXo])+'\s*,",
    re.IGNORECASE,
)
_SQL_FROM_CLAUSE_END_RE = re.compile(
    r"(?:WHERE|GROUP|HAVING|ORDER|LIMIT|UNION|INTERSECT|EXCEPT|WINDOW|"
    r"LEFT|RIGHT|INNER|OUTER|CROSS|NATURAL|JOIN|ON|USING)\b",
    re.IGNORECASE,
)
_SQL_TRAILING_AS_ALIAS_RE = re.compile(
    r'\s+AS\s+(?:"(?:""|[^"])+"|`(?:``|[^`])+`|\[[^\]]+\]|[A-Za-z_][A-Za-z0-9_]*)\s*$',
    re.IGNORECASE,
)
_SQL_TRAILING_BARE_ALIAS_RE = re.compile(
    r'\s+(?:"((?:""|[^"])+)"|`((?:``|[^`])+)`|\[([^\]]+)\]|([A-Za-z_][A-Za-z0-9_]*))\s*$'
)
_SQL_IDENT_TOKEN_RE = re.compile(
    r'(?:"((?:""|[^"])+)"|`((?:``|[^`])+)`|\[([^\]]+)\]|([A-Za-z_][A-Za-z0-9_]*))'
)


_SQL_LEX_DELIM_RE = re.compile(r"['\"`]|--|/\*")
_SQL_AGG_MATERIALIZER_RE = re.compile(
    r"\b(?:group_concat|json_group_array|json_group_object|jsonb_group_array|jsonb_group_object)\s*\(",
    re.IGNORECASE,
)


def _strip_sql_literals_with_totals(sql: str) -> Tuple[str, int, int, int]:
    """Single-pass C-accelerated SQL quote/comment stripper returning ``(cleaned_sql, max_lit_bytes, total_lit_bytes, lit_count)``."""
    out: List[str] = []
    max_lit_b = 0
    total_lit_b = 0
    lit_count = 0
    pos = 0
    n = len(sql)
    search = _SQL_LEX_DELIM_RE.search
    find = sql.find
    while pos < n:
        m = search(sql, pos)
        if m is None:
            out.append(sql[pos:])
            break
        start = m.start()
        if start > pos:
            out.append(sql[pos:start])
        tok = m.group(0)
        if tok == "--":
            nl = find("\n", start + 2)
            out.append(" ")
            pos = n if nl == -1 else nl
        elif tok == "/*":
            end_c = find("*/", start + 2)
            out.append(" ")
            pos = n if end_c == -1 else end_c + 2
        elif tok == "'":
            lit_start = start + 1
            cur = lit_start
            while cur < n:
                q = find("'", cur)
                if q == -1:
                    cur = n
                    break
                if q + 1 < n and sql[q + 1] == "'":
                    cur = q + 2
                    continue
                lit_b = _utf8_byte_len(sql[lit_start:q])
                if lit_b > max_lit_b:
                    max_lit_b = lit_b
                if lit_b > 0:
                    total_lit_b += lit_b
                    lit_count += 1
                cur = q + 1
                break
            out.append(" ")
            pos = cur
        else:
            q_ch = tok
            cur = start + 1
            while cur < n:
                q = find(q_ch, cur)
                if q == -1:
                    cur = n
                    break
                if q + 1 < n and sql[q + 1] == q_ch:
                    cur = q + 2
                    continue
                cur = q + 1
                break
            out.append(sql[start:cur])
            pos = cur
    return "".join(out), max_lit_b, total_lit_b, lit_count


def _strip_sql_literals_and_measure(sql: str) -> Tuple[str, int]:
    """Single-pass C-accelerated SQL quote/comment stripper returning ``(cleaned_sql, max_single_quoted_literal_bytes)``."""
    cleaned, max_lit_b, _, _ = _strip_sql_literals_with_totals(sql)
    return cleaned, max_lit_b


def _strip_sql_single_quotes_and_comments(sql: str) -> str:
    """Replaces SQL single-quoted string literals and comments with spaces while preserving quoted identifiers."""
    cleaned, _ = _strip_sql_literals_and_measure(sql)
    return cleaned


def _norm_sql_ident(match: re.Match) -> str:
    if match.group(1) is not None:
        return match.group(1).replace('""', '"').lower()
    if match.group(2) is not None:
        return match.group(2).replace("``", "`").lower()
    if match.group(3) is not None:
        return match.group(3).lower()
    return (match.group(4) or "").lower()


def _split_top_level_commas(expr: str) -> List[str]:
    parts: List[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(expr):
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(expr[start:idx])
            start = idx + 1
    parts.append(expr[start:])
    return parts


def _find_matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _find_top_level_keyword(text: str, kw_re: re.Pattern, start: int = 0) -> Optional[re.Match]:
    depth = 0
    n = len(text)
    i = start
    while i < n:
        ch = text[i]
        if ch == "(":
            depth += 1
            i += 1
            continue
        if ch == ")" and depth > 0:
            depth -= 1
            i += 1
            continue
        if depth == 0:
            m = kw_re.match(text, i)
            if m and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
                return m
        i += 1
    return None


_KW_UNION_RE = re.compile(r"UNION(?:\s+ALL)?\b", re.IGNORECASE)
_KW_FROM_END_RE = re.compile(r"(?:FROM|WHERE|UNION|INTERSECT|EXCEPT|ORDER|GROUP|LIMIT)\b", re.IGNORECASE)
_KW_SELECT_RE = re.compile(r"SELECT(?:\s+(?:DISTINCT|ALL))?\b", re.IGNORECASE)
_CTE_JOIN_ONLY_RE = re.compile(
    r"\bJOIN\s+"
    r'(?:"((?:""|[^"])+)"|`((?:``|[^`])+)`|\[([^\]]+)\]|([A-Za-z_][A-Za-z0-9_]*))'
    r'(?:\s+(?:AS\s+)?(?:"((?:""|[^"])+)"|`((?:``|[^`])+)`|\[([^\]]+)\]|([A-Za-z_][A-Za-z0-9_]*)))?',
    re.IGNORECASE,
)


def _find_from_clause_end(text: str, start: int) -> int:
    """Find the end of a FROM comma-list (stopping at clause keywords or unmatched ')')."""
    depth = 0
    n = len(text)
    i = start
    while i < n:
        ch = text[i]
        if ch == "(":
            depth += 1
            i += 1
            continue
        if ch == ")":
            if depth == 0:
                return i
            depth -= 1
            i += 1
            continue
        if depth == 0:
            m = _SQL_FROM_CLAUSE_END_RE.match(text, i)
            if m and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
                return i
        i += 1
    return n


def _extract_from_tables_and_aliases(sql_fragment: str) -> List[Tuple[str, Optional[str]]]:
    """Extract every (table_name, optional_alias) reference from FROM comma-lists and JOIN clauses (preserving duplicates)."""
    results: List[Tuple[str, Optional[str]]] = []
    # 1. Explicit JOIN <tbl> [AS <alias>] references
    for fm in _CTE_JOIN_ONLY_RE.finditer(sql_fragment):
        tbl = (
            fm.group(1).replace('""', '"')
            if fm.group(1) is not None
            else (
                fm.group(2).replace("``", "`")
                if fm.group(2) is not None
                else (fm.group(3) if fm.group(3) is not None else (fm.group(4) or ""))
            )
        ).lower()
        al_raw = (
            fm.group(5).replace('""', '"')
            if fm.group(5) is not None
            else (
                fm.group(6).replace("``", "`")
                if fm.group(6) is not None
                else (fm.group(7) if fm.group(7) is not None else (fm.group(8) or ""))
            )
        ).lower()
        alias = al_raw if (al_raw and al_raw not in _SQL_KEYWORDS_NO_COL) else None
        if tbl and tbl not in _SQL_KEYWORDS_NO_COL:
            results.append((tbl, alias))
    # 2. FROM <tbl1 [alias1], tbl2 [alias2], ...> references (stopping before JOIN/WHERE/etc. or ')')
    for m_from in re.finditer(r"\bFROM\b", sql_fragment, re.IGNORECASE):
        start_after = m_from.end()
        end_idx = _find_from_clause_end(sql_fragment, start_after)
        seg = sql_fragment[start_after:end_idx]
        for part in _split_top_level_commas(seg):
            p_str = part.strip()
            if not p_str or p_str.startswith("("):
                continue
            m_t = _SQL_IDENT_TOKEN_RE.match(p_str)
            if not m_t:
                continue
            tbl = _norm_sql_ident(m_t)
            if not tbl or tbl in _SQL_KEYWORDS_NO_COL:
                continue
            rest = p_str[m_t.end() :].lstrip()
            m_as = re.match(r"AS\b\s*", rest, re.IGNORECASE)
            if m_as:
                rest = rest[m_as.end() :]
            m_al = _SQL_IDENT_TOKEN_RE.match(rest)
            alias = None
            if m_al:
                cand = _norm_sql_ident(m_al)
                if cand and cand not in _SQL_KEYWORDS_NO_COL:
                    alias = cand
            results.append((tbl, alias))
    return results


def _split_projection_expr_and_alias(proj_item: str) -> Tuple[str, Optional[str]]:
    """Split a SELECT projection item into (source_expr, optional_output_alias)."""
    s = proj_item.strip()
    if not s:
        return "", None
    m_as = _SQL_TRAILING_AS_ALIAS_RE.search(s)
    if m_as:
        expr_part = s[: m_as.start()].strip()
        m_id = _SQL_IDENT_TOKEN_RE.search(s, m_as.start() + 3)
        alias = _norm_sql_ident(m_id) if m_id else None
        return expr_part, alias
    # Handle bare alias after a column/expression (e.g. "SELECT s a, s b")
    m_bare = _SQL_TRAILING_BARE_ALIAS_RE.search(s)
    if m_bare:
        cand = _norm_sql_ident(m_bare)
        prefix = s[: m_bare.start()].rstrip()
        if (
            cand
            and cand not in _SQL_KEYWORDS_NO_COL
            and prefix
            and (prefix[-1].isalnum() or prefix[-1] in ('_', ')', '"', '`', ']'))
        ):
            return prefix, cand
    return s, None


def _collect_select_projection_groups(sql_fragment: str) -> List[List[str]]:
    """Collect per-SELECT lists of top-level comma-separated projection items across ``sql_fragment``."""
    groups: List[List[str]] = []
    n = len(sql_fragment)
    for m_sel in re.finditer(r"\bSELECT(?:\s+(?:DISTINCT|ALL))?\b", sql_fragment, re.IGNORECASE):
        start = m_sel.end()
        # Scan at the nesting depth of this SELECT until a matching FROM/WHERE/UNION/closing ')'
        depth = 0
        i = start
        end_idx = n
        while i < n:
            ch = sql_fragment[i]
            if ch == "(":
                depth += 1
                i += 1
                continue
            if ch == ")":
                if depth == 0:
                    end_idx = i
                    break
                depth -= 1
                i += 1
                continue
            if depth == 0:
                m_end = _KW_FROM_END_RE.match(sql_fragment, i)
                if m_end and (i == 0 or not (sql_fragment[i - 1].isalnum() or sql_fragment[i - 1] == "_")):
                    end_idx = i
                    break
            i += 1
        proj = sql_fragment[start:end_idx]
        if proj.strip():
            items = [p for p in _split_top_level_commas(proj) if p.strip()]
            if items:
                groups.append(items)
    return groups


def _collect_select_projections(sql_fragment: str) -> List[str]:
    """Collect projection expressions from EVERY SELECT clause in ``sql_fragment`` (top-level and subqueries)."""
    items: List[str] = []
    for grp in _collect_select_projection_groups(sql_fragment):
        items.extend(grp)
    return items


_SQL_NON_FUNC_PAREN_KEYWORDS = frozenset(
    (_SQL_KEYWORDS_NO_COL - {"cast"})
    | {
        "into", "table", "index", "view", "trigger", "create", "insert",
        "update", "delete", "set", "filter", "window", "check", "unique",
        "primary", "foreign", "references", "constraint",
    }
)
_SQL_FUNC_CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_KW_GROUP_BY_END_RE = re.compile(
    r"(?:HAVING|ORDER|LIMIT|OFFSET|WINDOW|UNION|INTERSECT|EXCEPT)\b",
    re.IGNORECASE,
)
_SQL_CAST_TYPE_AS_RE = re.compile(
    r"\bAS\s+(?:BLOB|TEXT|INTEGER|INT|REAL|NUMERIC|VARCHAR|CHAR|CLOB|FLOAT|DOUBLE|ANY|NONE)\b",
    re.IGNORECASE,
)


def _collect_cte_names(cleaned_sql: str) -> set:
    """Collect CTE names declared across all ``WITH [RECURSIVE]`` clauses in ``cleaned_sql``."""
    names: set = set()
    n = len(cleaned_sql)
    for m_with in re.finditer(r"\bWITH\b", cleaned_sql, re.IGNORECASE):
        pos = m_with.end()
        m_rec = re.match(r"\s+RECURSIVE\b", cleaned_sql[pos:], re.IGNORECASE)
        if m_rec:
            pos += m_rec.end()
        while pos < n:
            while pos < n and cleaned_sql[pos].isspace():
                pos += 1
            m_name = _SQL_IDENT_TOKEN_RE.match(cleaned_sql, pos)
            if not m_name:
                break
            names.add(_norm_sql_ident(m_name))
            pos = m_name.end()
            while pos < n and cleaned_sql[pos].isspace():
                pos += 1
            if pos < n and cleaned_sql[pos] == "(":
                close_cols = _find_matching_paren(cleaned_sql, pos)
                if close_cols == -1:
                    break
                pos = close_cols + 1
                while pos < n and cleaned_sql[pos].isspace():
                    pos += 1
            m_as = re.match(r"AS\b(?:\s+(?:NOT\s+)?MATERIALIZED\b)?\s*", cleaned_sql[pos:], re.IGNORECASE)
            if not m_as:
                break
            pos += m_as.end()
            if pos >= n or cleaned_sql[pos] != "(":
                break
            close_body = _find_matching_paren(cleaned_sql, pos)
            if close_body == -1:
                break
            pos = close_body + 1
            while pos < n and cleaned_sql[pos].isspace():
                pos += 1
            if pos < n and cleaned_sql[pos] == ",":
                pos += 1
                continue
            break
    return names


def _count_sql_func_calls(cleaned_sql: str) -> int:
    """Count total SQL function & ``CAST(...)`` calls across ``cleaned_sql`` (excluding SQL keywords & CTE headers)."""
    cte_names = _collect_cte_names(cleaned_sql)
    total = 0
    for m in _SQL_FUNC_CALL_RE.finditer(cleaned_sql):
        fname = m.group(1).lower()
        if fname in _SQL_NON_FUNC_PAREN_KEYWORDS or fname in cte_names:
            continue
        total += 1
    return total


def _max_group_by_terms(cleaned_sql: str) -> int:
    """Return max top-level comma-separated term count across all ``GROUP BY`` clauses in ``cleaned_sql``."""
    max_terms = 0
    n = len(cleaned_sql)
    for m_gb in re.finditer(r"\bGROUP\s+BY\b", cleaned_sql, re.IGNORECASE):
        start = m_gb.end()
        depth = 0
        i = start
        end_idx = n
        while i < n:
            ch = cleaned_sql[i]
            if ch == "(":
                depth += 1
                i += 1
                continue
            if ch == ")":
                if depth == 0:
                    end_idx = i
                    break
                depth -= 1
                i += 1
                continue
            if depth == 0:
                m_end = _KW_GROUP_BY_END_RE.match(cleaned_sql, i)
                if m_end and (i == 0 or not (cleaned_sql[i - 1].isalnum() or cleaned_sql[i - 1] == "_")):
                    end_idx = i
                    break
            i += 1
        seg = cleaned_sql[start:end_idx]
        terms = [t for t in _split_top_level_commas(seg) if t.strip()]
        if len(terms) > max_terms:
            max_terms = len(terms)
    return max_terms


def _max_generator_col_ref_count(cleaned_sql: str) -> int:
    """Count max repeated column references across ALL SELECT projections and clauses when generators are present."""
    if not _SQL_AMP_GENERATOR_RE.search(cleaned_sql):
        return 0
    col_totals: Dict[str, int] = {}
    for proj_items in _collect_select_projection_groups(cleaned_sql):
        for item in proj_items:
            src_expr, _ = _split_projection_expr_and_alias(item)
            expr_no_cast_type = _SQL_CAST_TYPE_AS_RE.sub(" ", src_expr or item)
            _, counts = _scan_expr_ident_counts(expr_no_cast_type)
            for ident, cnt in counts.items():
                col_totals[ident] = col_totals.get(ident, 0) + cnt
    matches = list(_SQL_CLAUSE_START_RE.finditer(cleaned_sql))
    for idx, m in enumerate(matches):
        raw_kw = re.sub(r"\s+", "_", m.group(1).strip().lower())
        if raw_kw not in ("where", "having", "order_by", "group_by", "partition_by", "on"):
            continue
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned_sql)
        clause_text = _SQL_CAST_TYPE_AS_RE.sub(" ", cleaned_sql[start:end])
        _, counts = _scan_expr_ident_counts(clause_text)
        for ident, cnt in counts.items():
            col_totals[ident] = col_totals.get(ident, 0) + cnt
    return max(col_totals.values(), default=0)


def _check_vdbe_structural_limits(cleaned_sql: str) -> Optional[str]:
    """
    Fast O(N) pre-execution structural complexity gate (runs BEFORE expensive CTE/alias analysis):
      - Max 64 top-level comma-separated projections per SELECT clause
      - Max 64 total SQL function / CAST calls per query
      - Max 64 bind-parameter placeholder references per query
      - Max 16 top-level comma-separated terms in any GROUP BY clause
    """
    for proj_items in _collect_select_projection_groups(cleaned_sql):
        if len(proj_items) > _MAX_SQLITE_SELECT_PROJECTIONS:
            return (
                f"Query blocked: SELECT projection count ({len(proj_items)} > "
                f"{_MAX_SQLITE_SELECT_PROJECTIONS} max) exceeds safe VDBE memory limit."
            )

    func_calls = _count_sql_func_calls(cleaned_sql)
    if func_calls > _MAX_SQLITE_FUNC_CALLS:
        return (
            f"Query blocked: total SQL function call count ({func_calls} > "
            f"{_MAX_SQLITE_FUNC_CALLS} max) exceeds safe VDBE complexity limit."
        )

    param_scan_sql = _strip_quoted_idents_for_param_scan(cleaned_sql)
    param_ref_count = sum(1 for _ in _SQL_BIND_PARAM_RE.finditer(param_scan_sql))
    if param_ref_count > _MAX_SQLITE_PARAM_REFS:
        return (
            f"Query blocked: bind-parameter reference count ({param_ref_count} > "
            f"{_MAX_SQLITE_PARAM_REFS} max) exceeds safe VDBE memory limit."
        )

    gb_terms = _max_group_by_terms(cleaned_sql)
    if gb_terms > _MAX_SQLITE_GROUP_BY_TERMS:
        return (
            f"Query blocked: GROUP BY term count ({gb_terms} > "
            f"{_MAX_SQLITE_GROUP_BY_TERMS} max) exceeds safe materializer limit."
        )
    return None


def _has_recursive_cte(cleaned_sql: str) -> bool:
    """Return True if ``cleaned_sql`` uses ``RECURSIVE`` or defines any self-/mutually-referencing ``WITH`` CTE."""
    if re.search(r"\bRECURSIVE\b", cleaned_sql, re.IGNORECASE):
        return True
    if not re.search(r"\bWITH\b", cleaned_sql, re.IGNORECASE):
        return False
    n = len(cleaned_sql)
    for m_with in re.finditer(r"\bWITH\b", cleaned_sql, re.IGNORECASE):
        pos = m_with.end()
        cte_defs: List[Tuple[str, str]] = []
        while pos < n:
            while pos < n and cleaned_sql[pos].isspace():
                pos += 1
            m_name = _SQL_IDENT_TOKEN_RE.match(cleaned_sql, pos)
            if not m_name:
                break
            cte_name = _norm_sql_ident(m_name)
            pos = m_name.end()
            while pos < n and cleaned_sql[pos].isspace():
                pos += 1
            if pos < n and cleaned_sql[pos] == "(":
                close_cols = _find_matching_paren(cleaned_sql, pos)
                if close_cols == -1:
                    break
                pos = close_cols + 1
                while pos < n and cleaned_sql[pos].isspace():
                    pos += 1
            m_as = re.match(r"AS\b(?:\s+(?:NOT\s+)?MATERIALIZED\b)?\s*", cleaned_sql[pos:], re.IGNORECASE)
            if not m_as:
                break
            pos += m_as.end()
            if pos >= n or cleaned_sql[pos] != "(":
                break
            close_body = _find_matching_paren(cleaned_sql, pos)
            if close_body == -1:
                break
            cte_defs.append((cte_name, cleaned_sql[pos + 1 : close_body]))
            pos = close_body + 1
            while pos < n and cleaned_sql[pos].isspace():
                pos += 1
            if pos < n and cleaned_sql[pos] == ",":
                pos += 1
                continue
            break
        declared_names = [name for name, _ in cte_defs]
        for idx, (cte_name, cte_body) in enumerate(cte_defs):
            later_or_self = set(declared_names[idx:])
            for tbl, _ in _extract_from_tables_and_aliases(cte_body):
                if tbl in later_or_self:
                    return True
    return False


def _check_vdbe_complexity_and_param_budget(
    cleaned_sql: str,
    params: Optional[Any],
    *,
    max_lit_bytes: int,
    total_lit_bytes: int,
    lit_count: int,
    lit_param_cap: int,
    synthetic_fanout: int,
    is_cartesian_mat: bool,
) -> Optional[str]:
    """
    Architectural RT10-C2 & RT11-C2/C3 VDBE RAM & disk-spill pre-execution guard:
      - Enforces structural complexity limits via ``_check_vdbe_structural_limits``.
      - Enforces hard ``len(params) <= 64`` cap on both sequence and dict ``params``.
      - Computes exact per-parameter reference counts & byte lengths across ALL SQLite bind
        parameter syntaxes (``?``, ``?N``, ``:1``, ``@1``, ``$1``, ``:é``, ``$a::b``, ``$a(b)``),
        counting every supplied parameter unconditionally (``eff_rc = max(1, rc)``) even when
        regex match count is 0:
        * single param/literal <= 1 MiB on simple 1-param single-ref queries, <= 256 KiB otherwise
        * ref_count(p) * len(p) <= 2 MiB per parameter
        * sum(eff_rc(p) * len(p)) + total_lit_bytes <= 4 MiB globally
        * Under ANY materializer or table query, unconditional sum(param_bytes) & total weighted
          bytes are strictly capped (<= 64 KiB on tables/materializers, row-scaled <= 2 MiB //
          max_table_rows on tables, <= 256 B on WITH RECURSIVE + UNION/GROUP BY/DISTINCT).
    """
    struct_err = _check_vdbe_structural_limits(cleaned_sql)
    if struct_err is not None:
        return struct_err
    param_scan_sql = _strip_quoted_idents_for_param_scan(cleaned_sql)
    param_tokens = [m.group(0) for m in _SQL_BIND_PARAM_RE.finditer(param_scan_sql)]

    # 5. Materializer & simplicity classification
    has_with = bool(re.search(r"\bWITH\b", cleaned_sql, re.IGNORECASE))
    has_recursive = _has_recursive_cte(cleaned_sql)
    has_from = bool(re.search(r"\bFROM\b", cleaned_sql, re.IGNORECASE))
    has_group_by = bool(re.search(r"\bGROUP\s+BY\b", cleaned_sql, re.IGNORECASE))
    has_over = bool(re.search(r"\bOVER\s*\(", cleaned_sql, re.IGNORECASE))
    has_order_by = bool(re.search(r"\bORDER\s+BY\b", cleaned_sql, re.IGNORECASE))
    has_distinct = bool(re.search(r"\bDISTINCT\b", cleaned_sql, re.IGNORECASE))
    has_values = bool(re.search(r"\bVALUES\s*\(", cleaned_sql, re.IGNORECASE))
    has_union = bool(re.search(r"\b(?:UNION|INTERSECT|EXCEPT)\b", cleaned_sql, re.IGNORECASE))
    has_in_select = bool(re.search(r"\bIN\s*\(\s*SELECT\b", cleaned_sql, re.IGNORECASE))
    has_agg_mat = bool(_SQL_AGG_MATERIALIZER_RE.search(cleaned_sql))
    has_multi_source = _has_multi_source_from(cleaned_sql)
    has_subquery = bool(re.search(r"\(\s*SELECT\b", cleaned_sql, re.IGNORECASE))
    has_any_materializer = (
        has_group_by
        or has_over
        or has_order_by
        or has_distinct
        or has_union
        or has_in_select
        or has_with
        or has_recursive
        or has_agg_mat
        or has_values
    )
    is_simple_query = not (
        has_any_materializer
        or has_from
        or has_multi_source
        or has_subquery
        or ("||" in cleaned_sql)
    )

    def _p_bytes(val: Any) -> int:
        if isinstance(val, (bytes, bytearray, memoryview)):
            return len(val)
        if isinstance(val, str):
            return _utf8_byte_len(val)
        return 0

    # 6. Enforce len(params) <= 64 and compute unconditional sum(param_bytes) & ref_count(p) * len(p)
    raw_param_bytes = 0
    total_param_weighted = 0
    if params is not None:
        if isinstance(params, dict):
            if len(params) > _MAX_SQLITE_PARAM_REFS:
                return (
                    f"Query blocked: bound parameter count ({len(params)} > "
                    f"{_MAX_SQLITE_PARAM_REFS} max) exceeds safe VDBE memory limit."
                )
            key_lens: Dict[str, int] = {str(k): _p_bytes(v) for k, v in params.items()}
            bare_to_canon: Dict[str, str] = {}
            for k in key_lens:
                bare_to_canon[k] = k
                if k and k[0] in ":@$":
                    bare_to_canon[k[1:]] = k
                bare_to_canon[k.lstrip(":@$")] = k
            ref_counts_d: Dict[str, int] = {k: 0 for k in key_lens}
            for tok in param_tokens:
                if tok[0] in ":@$":
                    canon = bare_to_canon.get(tok) or bare_to_canon.get(tok[1:])
                    if canon is not None:
                        ref_counts_d[canon] = ref_counts_d.get(canon, 0) + 1
            for k, pb in key_lens.items():
                rc = ref_counts_d.get(k, 0)
                eff_rc = max(1, rc)
                raw_param_bytes += pb
                single_cap = min(
                    lit_param_cap,
                    _MAX_SQLITE_SINGLE_SIMPLE_PARAM_BYTES
                    if (is_simple_query and eff_rc == 1 and len(key_lens) == 1)
                    else _MAX_SQLITE_SINGLE_PARAM_BYTES,
                )
                if pb > single_cap or (
                    is_cartesian_mat and synthetic_fanout >= 2 and pb * synthetic_fanout > _MAX_SQLITE_FANOUT_TOTAL_BYTES
                ):
                    return (
                        f"Query blocked: bound parameter {k!r} ({pb} bytes) exceeds safe single-parameter cap "
                        f"({single_cap} bytes)."
                    )
                weighted = eff_rc * pb
                if weighted > _MAX_SQLITE_PER_PARAM_WEIGHTED_BYTES:
                    return (
                        f"Query blocked: repeated bound parameter {k!r} ({eff_rc}x * {pb} bytes = {weighted} bytes) "
                        f"exceeds safe per-parameter VDBE cap ({_MAX_SQLITE_PER_PARAM_WEIGHTED_BYTES} bytes)."
                    )
                total_param_weighted += weighted
        else:
            param_list = list(params)
            if len(param_list) > _MAX_SQLITE_PARAM_REFS:
                return (
                    f"Query blocked: bound parameter count ({len(param_list)} > "
                    f"{_MAX_SQLITE_PARAM_REFS} max) exceeds safe VDBE memory limit."
                )
            param_lens = [_p_bytes(v) for v in param_list]
            ref_counts_p = [0] * len(param_list)
            next_pos = 0
            named_to_idx: Dict[str, int] = {}
            for tok in param_tokens:
                if tok == "?":
                    idx = next_pos
                    next_pos += 1
                elif tok.startswith("?") and tok[1:].isdigit():
                    idx = int(tok[1:]) - 1
                    next_pos = max(next_pos, idx + 1)
                else:
                    if tok in named_to_idx:
                        idx = named_to_idx[tok]
                    else:
                        idx = next_pos
                        named_to_idx[tok] = idx
                        next_pos += 1
                if 0 <= idx < len(param_list):
                    ref_counts_p[idx] += 1
            for idx, pb in enumerate(param_lens):
                rc = ref_counts_p[idx]
                eff_rc = max(1, rc)
                raw_param_bytes += pb
                single_cap = min(
                    lit_param_cap,
                    _MAX_SQLITE_SINGLE_SIMPLE_PARAM_BYTES
                    if (is_simple_query and eff_rc == 1 and len(param_lens) == 1)
                    else _MAX_SQLITE_SINGLE_PARAM_BYTES,
                )
                if pb > single_cap or (
                    is_cartesian_mat and synthetic_fanout >= 2 and pb * synthetic_fanout > _MAX_SQLITE_FANOUT_TOTAL_BYTES
                ):
                    return (
                        f"Query blocked: bound parameter #{idx + 1} ({pb} bytes) exceeds safe single-parameter cap "
                        f"({single_cap} bytes)."
                    )
                weighted = eff_rc * pb
                if weighted > _MAX_SQLITE_PER_PARAM_WEIGHTED_BYTES:
                    return (
                        f"Query blocked: repeated bound parameter #{idx + 1} ({eff_rc}x * {pb} bytes = {weighted} bytes) "
                        f"exceeds safe per-parameter VDBE cap ({_MAX_SQLITE_PER_PARAM_WEIGHTED_BYTES} bytes)."
                    )
                total_param_weighted += weighted

    # 7. Enforce single SQL literal cap + unconditional raw & total weighted param/literal caps
    single_lit_cap = min(
        lit_param_cap,
        _MAX_SQLITE_SINGLE_SIMPLE_PARAM_BYTES if (is_simple_query and lit_count <= 1) else _MAX_SQLITE_SINGLE_PARAM_BYTES,
    )
    if max_lit_bytes > single_lit_cap or (
        is_cartesian_mat and synthetic_fanout >= 2 and max_lit_bytes * synthetic_fanout > _MAX_SQLITE_FANOUT_TOTAL_BYTES
    ):
        return (
            f"Query blocked: SQL string literal ({max_lit_bytes} bytes) exceeds safe cap "
            f"({single_lit_cap} bytes)."
        )

    total_weighted = total_param_weighted + total_lit_bytes
    if raw_param_bytes > _MAX_SQLITE_TOTAL_WEIGHTED_BYTES or total_weighted > _MAX_SQLITE_TOTAL_WEIGHTED_BYTES:
        return (
            f"Query blocked: total weighted parameter/literal footprint ({max(raw_param_bytes, total_weighted)} bytes) "
            f"exceeds safe VDBE memory cap ({_MAX_SQLITE_TOTAL_WEIGHTED_BYTES} bytes)."
        )
    if has_any_materializer and (raw_param_bytes > lit_param_cap or total_weighted > lit_param_cap):
        return (
            f"Query blocked: total weighted parameter/literal bytes ({max(raw_param_bytes, total_weighted)} bytes) in materialized "
            f"query exceeds safe cap ({lit_param_cap} bytes)."
        )
    if has_from:
        table_cap = min(lit_param_cap, _MAX_SQLITE_MAT_LITERAL_PARAM_BYTES)
        if raw_param_bytes > table_cap or total_weighted > table_cap:
            return (
                f"Query blocked: total parameter/literal bytes ({max(raw_param_bytes, total_weighted)} bytes) in table "
                f"query exceeds safe cap ({table_cap} bytes)."
            )
    return None


def _scan_expr_ident_counts(
    expr: str,
    cte_aliases: Optional[set] = None,
    cte_cols: Optional[set] = None,
) -> Tuple[int, Dict[str, int]]:
    """Scan qualified (tbl.col) and unqualified (col) identifier references inside an expression."""
    cte_ref_count = 0
    seen_ident_counts: Dict[str, int] = {}
    idx_e = 0
    ne = len(expr)
    aliases = cte_aliases or set()
    cols = cte_cols or set()
    while idx_e < ne:
        mt = _SQL_IDENT_TOKEN_RE.search(expr, idx_e)
        if not mt:
            break
        ident1 = _norm_sql_ident(mt)
        after1 = mt.end()
        while after1 < ne and expr[after1].isspace():
            after1 += 1
        # Skip function call names (ident followed by '(')
        if after1 < ne and expr[after1] == "(":
            idx_e = after1 + 1
            continue
        # Handle qualified tbl.col — normalize x.s -> s so aliased self-joins cannot evade amplification counts
        if after1 < ne and expr[after1] == ".":
            after_dot = after1 + 1
            while after_dot < ne and expr[after_dot].isspace():
                after_dot += 1
            mt2 = _SQL_IDENT_TOKEN_RE.match(expr, after_dot)
            if mt2:
                ident2 = _norm_sql_ident(mt2)
                idx_e = mt2.end()
                if cte_aliases is not None:
                    if ident1 in aliases:
                        cte_ref_count += 1
                        seen_ident_counts[ident2] = seen_ident_counts.get(ident2, 0) + 1
                else:
                    seen_ident_counts[ident2] = seen_ident_counts.get(ident2, 0) + 1
                continue
        idx_e = mt.end()
        if ident1 in _SQL_KEYWORDS_NO_COL:
            continue
        if cols:
            if ident1 in cols:
                cte_ref_count += 1
        elif cte_aliases is not None:
            cte_ref_count += 1
        seen_ident_counts[ident1] = seen_ident_counts.get(ident1, 0) + 1
    return cte_ref_count, seen_ident_counts


_SQL_JSON_MUTATOR_RE = re.compile(
    r"\b(?:jsonb|json_set|json_insert|json_replace|json_patch|json_remove|json_array|json_object|json_pretty|"
    r"json_group_array|json_group_object|jsonb_set|jsonb_insert|jsonb_replace|jsonb_patch|jsonb_remove|"
    r"jsonb_array|jsonb_object|jsonb_group_array|jsonb_group_object)\s*\(",
    re.IGNORECASE,
)
_SQL_QUOTED_IDENT_RE = re.compile(r'"(?:""|[^"])*"|`(?:``|[^`])*`|\[[^\]]*\]')


def _strip_quoted_idents_for_param_scan(cleaned_sql: str) -> str:
    """Replace double-quoted, backtick-quoted, and bracket-quoted SQL identifiers with spaces before scanning bind parameters."""
    if '"' not in cleaned_sql and "`" not in cleaned_sql and "[" not in cleaned_sql:
        return cleaned_sql
    return _SQL_QUOTED_IDENT_RE.sub(" ", cleaned_sql)


_SQL_BIND_PARAM_RE = re.compile(
    r"\?\d*|\$[^\s,();'\"`\[\]+\-*/|=<>&!~^%.]+(?:\([^()\s]*\))?|[:@][^\s,();'\"`\[\]+\-*/|=<>&!~^%.]+"
)
_SQL_CLAUSE_START_RE = re.compile(
    r"\b(SELECT(?:\s+(?:DISTINCT|ALL))?|WHERE|HAVING|ORDER\s+BY|GROUP\s+BY|PARTITION\s+BY|WINDOW|ON|FROM|LIMIT|OFFSET|VALUES|UNION(?:\s+ALL)?|INTERSECT|EXCEPT)\b",
    re.IGNORECASE,
)
_SQL_EXPR_DELIM_RE = re.compile(
    r"(?:<>|!=|<=|>=|[=<>,;]|\b(?:AND|OR)\b)",
    re.IGNORECASE,
)


def _extract_clause_amp_segments(sql_fragment: str) -> List[Tuple[str, str]]:
    """
    Extract ``(clause_kind, expression_chunk)`` pairs for every expression containing ``||`` or
    concat/JSON builders across ALL SQL clauses (``select``, ``where``, ``having``, ``order_by``,
    ``group_by``, ``on``), including nested subqueries.
    """
    if not _SQL_REPEAT_AMP_OP_RE.search(sql_fragment):
        return []
    matches = list(_SQL_CLAUSE_START_RE.finditer(sql_fragment))
    segments: List[Tuple[str, str]] = []
    if not matches:
        for chunk in _SQL_EXPR_DELIM_RE.split(sql_fragment):
            if _SQL_REPEAT_AMP_OP_RE.search(chunk):
                segments.append(("expr", chunk))
        return segments

    for idx, m in enumerate(matches):
        raw_kw = re.sub(r"\s+", "_", m.group(1).strip().lower())
        if raw_kw.startswith("select"):
            clause_kind = "select"
        elif raw_kw in ("where", "having", "order_by", "group_by", "partition_by", "window", "on", "limit", "offset", "values"):
            clause_kind = raw_kw
        else:
            continue
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(sql_fragment)
        clause_text = sql_fragment[start:end]
        if not _SQL_REPEAT_AMP_OP_RE.search(clause_text):
            continue
        for chunk in _SQL_EXPR_DELIM_RE.split(clause_text):
            if _SQL_REPEAT_AMP_OP_RE.search(chunk):
                segments.append((clause_kind, chunk))
    return segments


def _max_bind_param_repeat_in_expr(expr: str) -> int:
    """Count max repeated bind-parameter placeholders (``?``, ``?1``, ``:1``, ``@1``, ``$1``, ``:é``, ``$a::b``) inside a concat expr."""
    if not _SQL_REPEAT_AMP_OP_RE.search(expr):
        return 0
    counts: Dict[str, int] = {}
    for m in _SQL_BIND_PARAM_RE.finditer(_strip_quoted_idents_for_param_scan(expr)):
        tok = m.group(0).lower()
        key = "?" if tok == "?" else tok
        counts[key] = counts.get(key, 0) + 1
    return max(counts.values(), default=0)


def _check_full_query_concat_amplification(
    sql: str,
    cleaned: str,
    params: Optional[Any],
    *,
    max_lit_bytes: Optional[int] = None,
    max_reg_cell_bytes: int = 0,
    gen_cap: int = _MAX_SQLITE_BLOB_BYTES,
    printf_cap: int = _MAX_SQLITE_BLOB_BYTES,
) -> Optional[str]:
    """
    Full-query clause-agnostic ``||`` (``OP_Concat``) amplification guard scanning ``SELECT``,
    ``WHERE``, ``HAVING``, ``ORDER BY``, ``GROUP BY``, and ``ON`` outside SQL string literals.
    """
    total_concat_ops = cleaned.count("||")
    has_gen = bool(_SQL_AMP_GENERATOR_RE.search(cleaned))

    if total_concat_ops > 0:
        max_lit_b = _max_sql_single_quoted_literal_bytes(sql) if max_lit_bytes is None else max_lit_bytes
    else:
        max_lit_b = 0
    max_param_b = 0
    if params is not None:
        param_vals = params.values() if isinstance(params, dict) else params
        for pv in param_vals:
            if isinstance(pv, (bytes, bytearray, memoryview)):
                pb = len(pv)
            elif isinstance(pv, str):
                pb = _utf8_byte_len(pv)
            else:
                pb = 0
            if pb > max_param_b:
                max_param_b = pb

    max_operand_b = max(max_lit_b, max_param_b, max_reg_cell_bytes)

    if total_concat_ops > 0:
        if total_concat_ops >= 20:
            return (
                f"Query blocked: excessive string concatenation chain ({total_concat_ops} || operators >= 20 max) "
                "which can trigger quadratic SQLite OP_Concat RAM amplification."
            )
        can_gen_8k = has_gen and max(gen_cap, printf_cap) >= 8192
        if total_concat_ops >= 12 and (max_operand_b >= 8192 or can_gen_8k or has_gen):
            return (
                f"Query blocked: concatenation chain ({total_concat_ops} || operators) combined with "
                "a literal, bind parameter, table cell, or generator >= 8 KiB is disallowed."
            )
        # Linear & quadratic SQLite left-associative OP_Concat intermediate buffer footprint check (> 8 MiB)
        if max_operand_b > 0:
            linear_bytes = (total_concat_ops + 1) * max_operand_b
            quad_peak_bytes = (total_concat_ops * (total_concat_ops + 3) // 2) * max_operand_b
            if linear_bytes > _MAX_SQLITE_CONCAT_BUDGET_BYTES or quad_peak_bytes > _MAX_SQLITE_CONCAT_BUDGET_BYTES:
                return (
                    f"Query blocked: projected || concatenation footprint "
                    f"({max(linear_bytes, quad_peak_bytes)} bytes > {_MAX_SQLITE_CONCAT_BUDGET_BYTES} bytes cap) "
                    "is disallowed."
                )

    # Scan EVERY clause (SELECT, WHERE, HAVING, ORDER BY, GROUP BY, ON) for repeated column/param || amplification
    for clause_kind, chunk in _extract_clause_amp_segments(cleaned):
        if "||" not in chunk:
            continue
        ident_mult = _max_expr_repeat_multiplier(chunk)
        param_mult = _max_bind_param_repeat_in_expr(chunk)
        is_non_select = clause_kind != "select"
        if has_gen and ident_mult >= 2:
            return (
                f"Query blocked: repeating/concatenating a generated column ({ident_mult}x) "
                f"in {clause_kind.upper()} clause is disallowed."
            )
        if is_non_select and (ident_mult >= 4 or param_mult >= 4):
            return (
                f"Query blocked: repeated column/parameter concatenation ({max(ident_mult, param_mult)}x >= 4) "
                f"in {clause_kind.upper()} clause is disallowed."
            )
        if param_mult >= 8 or (param_mult >= 4 and max_param_b >= 4096):
            return (
                f"Query blocked: repeated bind-parameter concatenation ({param_mult}x) "
                f"in {clause_kind.upper()} clause is disallowed."
            )
    return None


def _max_expr_repeat_multiplier(expr: str, dup_aliases: Optional[set] = None) -> int:
    """Return max repeated-column amplification factor in an expression with || / concat / JSON builders."""
    if not _SQL_REPEAT_AMP_OP_RE.search(expr):
        return 1
    src_expr, _ = _split_projection_expr_and_alias(expr)
    _, counts = _scan_expr_ident_counts(src_expr or expr)
    local_max = max(counts.values(), default=1)
    if dup_aliases:
        dup_refs = sum(cnt for ident, cnt in counts.items() if ident in dup_aliases)
        if dup_refs > local_max:
            return dup_refs
    return local_max


def _check_recursive_cte_amplification(sql: str, *, cleaned: Optional[str] = None) -> Optional[str]:
    """
    Detect exponential string-doubling, memory-amplification, and planner-explosion patterns inside:
      1. EVERY ``WITH`` clause (top-level AND inside subqueries, WITH or WITHOUT ``RECURSIVE``):
         - Total CTE definitions capped at ``<= 6`` per query.
         - Self-referencing CTEs blocked from calling amplification functions (in BOTH base and
           recursive branches), self-joining themselves ``>= 2`` times, or doubling strings via ``||``.
         - Multi-reference CTE self-joins (``FROM a x, a y`` where the same CTE is referenced
           ``>= 2`` times) blocked when concatenated/amplified OR chained ``>= 3`` stages / ``> 16x``
           planner fanout (defeating multi-stage 4-way self-join SQLite prepare-time planner hangs).
         - Joining a recursive CTE with a generator CTE/subquery (``DISTINCT``/Cartesian amplification).
      2. Multi-CTE / subquery column aliasing (``SELECT s AS a, s AS b, ...``) and chained ``||``
         amplification before SQLite executes C-level ``OP_Concat`` or query planning.
    """
    cleaned = _strip_sql_single_quotes_and_comments(sql) if cleaned is None else cleaned
    n = len(cleaned)
    total_cte_defs = 0
    global_dup_aliases: set = set()

    # 1. Inspect EVERY WITH clause (top-level and nested in subqueries, with or without RECURSIVE)
    for m_with in re.finditer(r"\bWITH\b", cleaned, re.IGNORECASE):
        pos = m_with.end()
        m_rec_kw = re.match(r"\s+RECURSIVE\b", cleaned[pos:], re.IGNORECASE)
        if m_rec_kw:
            pos += m_rec_kw.end()

        cte_amp: Dict[str, Dict[str, Any]] = {}
        while pos < n:
            while pos < n and cleaned[pos].isspace():
                pos += 1
            m_name = _SQL_IDENT_TOKEN_RE.match(cleaned, pos)
            if not m_name:
                break
            cte_name = _norm_sql_ident(m_name)
            total_cte_defs += 1
            if total_cte_defs > _MAX_SQL_CTE_DEFS:
                return (
                    f"Query blocked: too many CTE definitions ({total_cte_defs} > {_MAX_SQL_CTE_DEFS} max) "
                    "which can trigger SQLite query-planner hang or exponential amplification."
                )
            pos = m_name.end()
            while pos < n and cleaned[pos].isspace():
                pos += 1

            cte_cols: set = set()
            if pos < n and cleaned[pos] == "(":
                close_cols = _find_matching_paren(cleaned, pos)
                if close_cols == -1:
                    break
                for col_part in _split_top_level_commas(cleaned[pos + 1 : close_cols]):
                    mc = _SQL_IDENT_TOKEN_RE.search(col_part)
                    if mc:
                        cte_cols.add(_norm_sql_ident(mc))
                pos = close_cols + 1
                while pos < n and cleaned[pos].isspace():
                    pos += 1

            m_as = re.match(r"AS\b(?:\s+(?:NOT\s+)?MATERIALIZED\b)?\s*", cleaned[pos:], re.IGNORECASE)
            if not m_as:
                break
            pos += m_as.end()
            if pos >= n or cleaned[pos] != "(":
                break
            close_body = _find_matching_paren(cleaned, pos)
            if close_body == -1:
                break
            cte_body = cleaned[pos + 1 : close_body]
            pos = close_body + 1

            # Determine whether this CTE is self-referencing (works WITH or WITHOUT RECURSIVE keyword!)
            m_union = _find_top_level_keyword(cte_body, _KW_UNION_RE)
            rec_part = cte_body[m_union.end() :] if m_union is not None else cte_body
            base_part = cte_body[: m_union.start()] if m_union is not None else ""

            from_pairs = _extract_from_tables_and_aliases(rec_part)
            self_ref_aliases = {cte_name}
            self_ref_count_in_rec = 0
            for tbl, al in from_pairs:
                if tbl == cte_name:
                    self_ref_count_in_rec += 1
                    if al:
                        self_ref_aliases.add(al)
            is_self_ref = self_ref_count_in_rec > 0

            # Also check self-reference inside nested subqueries or body even without UNION
            if not is_self_ref and m_union is not None:
                all_pairs = _extract_from_tables_and_aliases(cte_body)
                for tbl, al in all_pairs:
                    if tbl == cte_name:
                        is_self_ref = True
                        self_ref_count_in_rec += 1
                        if al:
                            self_ref_aliases.add(al)

            if is_self_ref:
                if self_ref_count_in_rec >= 2:
                    return (
                        f"Recursive CTE {cte_name!r} blocked: referencing itself {self_ref_count_in_rec} times "
                        "in the recursive branch (exponential branching) is disallowed."
                    )
                # Reject amplification generators in BOTH base and recursive branches of a recursive CTE
                # (blocks DISTINCT / multi-row materialization of recursive printf/zeroblob/etc.)
                if _SQL_RECURSIVE_AMP_FN_RE.search(cte_body):
                    return (
                        f"Recursive CTE {cte_name!r} blocked: string/JSON/blob amplification function "
                        "(printf/format/zeroblob/randomblob/replace/hex/quote/JSON) inside a self-referencing CTE is disallowed."
                    )
                # Harvest explicit column aliases from the base SELECT list when header omitted columns
                if base_part:
                    m_base_sel = _find_top_level_keyword(base_part, _KW_SELECT_RE)
                    if m_base_sel is not None:
                        m_base_end = _find_top_level_keyword(base_part, _KW_FROM_END_RE, m_base_sel.end())
                        base_proj = base_part[
                            m_base_sel.end() : (m_base_end.start() if m_base_end else len(base_part))
                        ]
                        for item in _split_top_level_commas(base_proj):
                            _, b_alias = _split_projection_expr_and_alias(item)
                            if b_alias:
                                cte_cols.add(b_alias)

                proj_items = _collect_select_projections(rec_part) or [rec_part]
                for expr in proj_items:
                    has_concat_op = "||" in expr
                    has_concat_fn = bool(re.search(r"\bconcat(?:_ws)?\s*\(", expr, re.IGNORECASE))
                    has_rec_amp_fn = bool(_SQL_RECURSIVE_AMP_FN_RE.search(expr))
                    if not (has_concat_op or has_concat_fn or has_rec_amp_fn):
                        continue

                    src_expr, _ = _split_projection_expr_and_alias(expr)
                    cte_ref_count, seen_ident_counts = _scan_expr_ident_counts(
                        src_expr or expr, cte_aliases=self_ref_aliases, cte_cols=cte_cols
                    )

                    if has_rec_amp_fn:
                        return (
                            f"Recursive CTE {cte_name!r} blocked: string/JSON/blob amplification function "
                            "inside a self-referencing CTE is disallowed."
                        )
                    if cte_ref_count >= 2 or any(cnt >= 2 for cnt in seen_ident_counts.values()):
                        return (
                            f"Recursive CTE {cte_name!r} blocked: exponential string-doubling concatenation "
                            "(self/mutual || referencing recursive CTE columns) is disallowed."
                        )
                    if cte_ref_count >= 1 and (has_concat_op or has_concat_fn) and _SQL_SUBSTR_FN_RE.search(expr):
                        return (
                            f"Recursive CTE {cte_name!r} blocked: substr()+|| string amplification "
                            "inside a self-referencing CTE is disallowed."
                        )

            # Track non-recursive / multi-CTE chained amplification, self-joins, & planner fanout
            body_pairs = _extract_from_tables_and_aliases(cte_body)
            body_table_counts: Dict[str, int] = {}
            for tbl, _ in body_pairs:
                body_table_counts[tbl] = body_table_counts.get(tbl, 0) + 1
            up_ref_counts = {u: cnt for u, cnt in body_table_counts.items() if u in cte_amp}
            upstream_refs = list(up_ref_counts.keys())
            upstream_gen = any(cte_amp[u]["has_gen"] for u in upstream_refs)
            upstream_dup_gen = any(cte_amp[u]["has_dup_gen"] for u in upstream_refs)
            upstream_rec = any(cte_amp[u]["is_recursive"] for u in upstream_refs)
            upstream_mult = max((cte_amp[u]["total_mult"] for u in upstream_refs), default=1)
            upstream_dup_aliases: set = set()
            for u in upstream_refs:
                upstream_dup_aliases.update(cte_amp[u]["dup_aliases"])

            body_projs = _collect_select_projections(cte_body) or [cte_body]
            has_body_amp_op = bool(_SQL_REPEAT_AMP_OP_RE.search(cte_body))
            local_mult = max(
                (_max_expr_repeat_multiplier(e, dup_aliases=upstream_dup_aliases) for e in body_projs),
                default=1,
            )

            # Detect multi-reference CTE self-joins (e.g. FROM a x, a y, a z, a w)
            max_self_join_refs = max(up_ref_counts.values(), default=0)
            up_stages = max((cte_amp[u]["self_join_stages"] for u in upstream_refs), default=0)
            up_fanout = max((cte_amp[u]["self_join_fanout"] for u in upstream_refs), default=1)
            if max_self_join_refs >= 2:
                self_join_stages = up_stages + 1
                self_join_fanout = max(
                    (cte_amp[u]["self_join_fanout"] * cnt for u, cnt in up_ref_counts.items() if cnt >= 2),
                    default=max_self_join_refs,
                )
                if has_body_amp_op or upstream_gen or bool(_SQL_AMP_GENERATOR_RE.search(cte_body)):
                    return (
                        f"CTE {cte_name!r} blocked: self-joining a CTE {max_self_join_refs} times with "
                        "concatenation/amplification is disallowed."
                    )
                if (
                    self_join_stages >= _MAX_SQL_CTE_SELF_JOIN_STAGES
                    or self_join_fanout > _MAX_SQL_CTE_SELF_JOIN_FANOUT
                ):
                    return (
                        f"CTE {cte_name!r} blocked: chained CTE self-join ({self_join_stages} stages, "
                        f"{self_join_fanout}x fanout) exceeds safe planner limit."
                    )
            else:
                self_join_stages = up_stages
                self_join_fanout = up_fanout

            # Reject crossing a recursive CTE with a generator CTE inside a downstream CTE
            if upstream_rec and (upstream_gen or bool(_SQL_AMP_GENERATOR_RE.search(cte_body))):
                return (
                    f"CTE {cte_name!r} blocked: combining a recursive CTE with a string/JSON/blob "
                    "generator is disallowed."
                )

            # Detect column-duplication aliasing (e.g. SELECT s AS a, s AS b FROM t)
            proj_ident_totals: Dict[str, int] = {}
            ident_to_out_aliases: Dict[str, set] = {}
            max_concat_total_refs = 1
            for e in body_projs:
                rhs_e, out_al = _split_projection_expr_and_alias(e)
                _, e_counts = _scan_expr_ident_counts(rhs_e or e)
                for k_id, v_cnt in e_counts.items():
                    proj_ident_totals[k_id] = proj_ident_totals.get(k_id, 0) + v_cnt
                    ident_to_out_aliases.setdefault(k_id, set()).add(out_al or k_id)
                if _SQL_REPEAT_AMP_OP_RE.search(e):
                    max_concat_total_refs = max(max_concat_total_refs, sum(e_counts.values()))

            cte_dup_aliases: set = set()
            for k_id, total_c in proj_ident_totals.items():
                if total_c >= 2 or k_id in upstream_dup_aliases:
                    cte_dup_aliases.update(ident_to_out_aliases.get(k_id, set()))
            if cte_cols and any(v >= 2 for v in proj_ident_totals.values()):
                cte_dup_aliases.update(cte_cols)
            global_dup_aliases.update(cte_dup_aliases)

            duplicates_col = any(v >= 2 for v in proj_ident_totals.values())
            has_gen = bool(_SQL_AMP_GENERATOR_RE.search(cte_body)) or upstream_gen
            has_dup_gen = upstream_dup_gen or (has_gen and duplicates_col)
            eff_mult = max(local_mult, max_concat_total_refs if upstream_dup_gen else 1)
            total_mult = upstream_mult * eff_mult

            if (has_gen and local_mult >= 2) or (upstream_dup_gen and max_concat_total_refs >= 2):
                return (
                    f"CTE {cte_name!r} blocked: concatenating/multiplying a generated string or blob "
                    "(printf/format/zeroblob/hex/JSON + repeated self-concatenation) is disallowed."
                )
            if total_mult >= 8:
                return (
                    f"CTE {cte_name!r} blocked: chained exponential string concatenation across CTEs "
                    f"(amplification factor {total_mult}x) is disallowed."
                )
            cte_amp[cte_name] = {
                "has_gen": has_gen,
                "has_dup_gen": has_dup_gen,
                "total_mult": total_mult,
                "is_recursive": is_self_ref or upstream_rec,
                "self_join_stages": self_join_stages,
                "self_join_fanout": self_join_fanout,
                "dup_aliases": cte_dup_aliases,
            }

            # Advance to next CTE if separated by ','
            while pos < n and cleaned[pos].isspace():
                pos += 1
            if pos < n and cleaned[pos] == ",":
                pos += 1
                continue
            break

        # Inspect the outer query tail of this WITH clause for chained amplification & CTE self-joins
        if cte_amp and pos < n:
            depth = 0
            tail_end = n
            for idx_t in range(pos, n):
                ch_t = cleaned[idx_t]
                if ch_t == "(":
                    depth += 1
                elif ch_t == ")":
                    if depth == 0:
                        tail_end = idx_t
                        break
                    depth -= 1
            tail_sql = cleaned[pos:tail_end]
            tail_pairs = _extract_from_tables_and_aliases(tail_sql)
            tail_table_counts: Dict[str, int] = {}
            for tbl, _ in tail_pairs:
                tail_table_counts[tbl] = tail_table_counts.get(tbl, 0) + 1
            tail_up_counts = {u: cnt for u, cnt in tail_table_counts.items() if u in cte_amp}
            tail_refs = list(tail_up_counts.keys())
            if tail_refs:
                tail_dup_aliases: set = set()
                for u in tail_refs:
                    tail_dup_aliases.update(cte_amp[u]["dup_aliases"])
                tail_projs = _collect_select_projections(tail_sql)
                tail_clause_exprs = [chunk for _, chunk in _extract_clause_amp_segments(tail_sql)]
                tail_all_exprs = tail_projs + tail_clause_exprs
                tail_mult = max(
                    (_max_expr_repeat_multiplier(e, dup_aliases=tail_dup_aliases) for e in tail_all_exprs),
                    default=1,
                )
                tail_has_amp_op = bool(_SQL_REPEAT_AMP_OP_RE.search(tail_sql))
                tail_up_gen = any(cte_amp[u]["has_gen"] for u in tail_refs)
                tail_has_gen = tail_up_gen or bool(_SQL_AMP_GENERATOR_RE.search(tail_sql))
                tail_up_dup_gen = any(cte_amp[u]["has_dup_gen"] for u in tail_refs)
                tail_up_rec = any(cte_amp[u]["is_recursive"] for u in tail_refs)
                tail_up_mult = max((cte_amp[u]["total_mult"] for u in tail_refs), default=1)
                tail_max_sj = max(tail_up_counts.values(), default=0)
                if tail_max_sj >= 2:
                    tail_stages = max((cte_amp[u]["self_join_stages"] for u in tail_refs), default=0) + 1
                    tail_fanout = max(
                        (cte_amp[u]["self_join_fanout"] * cnt for u, cnt in tail_up_counts.items() if cnt >= 2),
                        default=tail_max_sj,
                    )
                    if tail_has_amp_op or tail_has_gen:
                        return (
                            f"Query blocked: self-joining a CTE {tail_max_sj} times with "
                            "concatenation/amplification is disallowed."
                        )
                    if (
                        tail_stages >= _MAX_SQL_CTE_SELF_JOIN_STAGES
                        or tail_fanout > _MAX_SQL_CTE_SELF_JOIN_FANOUT
                    ):
                        return (
                            f"Query blocked: chained CTE self-join ({tail_stages} stages, "
                            f"{tail_fanout}x fanout) exceeds safe planner limit."
                        )
                if tail_up_rec and tail_up_gen:
                    return (
                        "Query blocked: joining a recursive CTE with a string/JSON/blob "
                        "generator CTE is disallowed."
                    )
                if tail_up_rec and re.search(r"\(\s*SELECT\b", tail_sql, re.IGNORECASE) and _SQL_AMP_GENERATOR_RE.search(tail_sql):
                    return (
                        "Query blocked: joining a recursive CTE with a string/JSON/blob "
                        "generator subquery is disallowed."
                    )
                if (tail_has_gen and tail_mult >= 2) or (tail_up_dup_gen and tail_has_amp_op and tail_mult >= 2):
                    return (
                        "Query blocked: concatenating/multiplying a CTE-generated string or blob "
                        "multiple times is disallowed."
                    )
                if tail_up_mult * tail_mult >= 8:
                    return (
                        f"Query blocked: chained exponential string concatenation "
                        f"(amplification factor {tail_up_mult * tail_mult}x) is disallowed."
                    )

    # 2. Subquery / single-SELECT amplification check (even without WITH), including column-aliasing propagation
    # Neutralize strictly scalar numeric printf/format (e.g. printf('%.4f', col)) so normal tabular
    # rounding alongside CASE WHEN does not false-positive as a string-amplification bomb.
    amp_cleaned = cleaned
    if _SQL_SAFE_SCALAR_NUM_PRINTF_RE.search(sql):
        amp_cleaned = _strip_sql_single_quotes_and_comments(
            _SQL_SAFE_SCALAR_NUM_PRINTF_RE.sub("round(", sql)
        )
    amp_n = len(amp_cleaned)
    if _SQL_REPEAT_AMP_OP_RE.search(amp_cleaned):
        has_any_gen = bool(_SQL_AMP_GENERATOR_RE.search(amp_cleaned))
        select_proj_lists: List[List[str]] = []
        for m_sel in re.finditer(r"\bSELECT(?:\s+(?:DISTINCT|ALL))?\b", amp_cleaned, re.IGNORECASE):
            start = m_sel.end()
            depth = 0
            i = start
            end_idx = amp_n
            while i < amp_n:
                ch = amp_cleaned[i]
                if ch == "(":
                    depth += 1
                    i += 1
                    continue
                if ch == ")":
                    if depth == 0:
                        end_idx = i
                        break
                    depth -= 1
                    i += 1
                    continue
                if depth == 0:
                    m_end = _KW_FROM_END_RE.match(amp_cleaned, i)
                    if m_end and (i == 0 or not (amp_cleaned[i - 1].isalnum() or amp_cleaned[i - 1] == "_")):
                        end_idx = i
                        break
                i += 1
            select_proj_lists.append(_split_top_level_commas(amp_cleaned[start:end_idx]))

        # Harvest duplicated column aliases from innermost -> outermost SELECTs (e.g. SELECT s AS a, s AS b, ...)
        subq_dup_aliases: set = set(global_dup_aliases)
        for proj_items in reversed(select_proj_lists):
            src_totals: Dict[str, int] = {}
            src_to_aliases: Dict[str, set] = {}
            for item in proj_items:
                rhs_e, out_al = _split_projection_expr_and_alias(item)
                _, item_counts = _scan_expr_ident_counts(rhs_e or item)
                for k_id, v_cnt in item_counts.items():
                    src_totals[k_id] = src_totals.get(k_id, 0) + v_cnt
                    src_to_aliases.setdefault(k_id, set()).add(out_al or k_id)
            for k_id, total_c in src_totals.items():
                if total_c >= 2 or k_id in subq_dup_aliases:
                    subq_dup_aliases.update(src_to_aliases.get(k_id, set()))

        prod_mult = 1
        for proj_items in select_proj_lists:
            sel_mult = max(
                (_max_expr_repeat_multiplier(e, dup_aliases=subq_dup_aliases) for e in proj_items),
                default=1,
            )
            if sel_mult >= 2:
                if has_any_gen:
                    return (
                        "Query blocked: repeating/concatenating a generated string or blob "
                        "within a query is disallowed."
                    )
                prod_mult *= sel_mult
                if prod_mult >= 8:
                    return (
                        f"Query blocked: chained subquery string-concatenation amplification "
                        f"({prod_mult}x) is disallowed."
                    )

        # Also inspect non-SELECT clauses (WHERE, HAVING, ORDER BY, GROUP BY, ON) with alias propagation
        for clause_kind, chunk in _extract_clause_amp_segments(amp_cleaned):
            if clause_kind == "select":
                continue
            cl_mult = _max_expr_repeat_multiplier(chunk, dup_aliases=subq_dup_aliases)
            if cl_mult >= 2 and has_any_gen:
                return (
                    f"Query blocked: repeating/concatenating a generated string or blob ({cl_mult}x) "
                    f"in {clause_kind.upper()} clause is disallowed."
                )
            if cl_mult >= 4:
                return (
                    f"Query blocked: repeated column concatenation ({cl_mult}x >= 4) "
                    f"in {clause_kind.upper()} clause is disallowed."
                )

    return None


def _has_multi_source_from(cleaned_sql: str) -> bool:
    """Return True if ``cleaned_sql`` uses an explicit JOIN or a comma-separated multi-source FROM clause."""
    if re.search(r"\bJOIN\b", cleaned_sql, re.IGNORECASE):
        return True
    for m_from in re.finditer(r"\bFROM\b", cleaned_sql, re.IGNORECASE):
        end_idx = _find_from_clause_end(cleaned_sql, m_from.end())
        seg = cleaned_sql[m_from.end() : end_idx]
        parts = [p.strip() for p in _split_top_level_commas(seg) if p.strip()]
        if len(parts) >= 2:
            return True
    return False


def _estimate_values_fanout(cleaned_sql: str) -> int:
    """Estimate multiplicative row fanout across all ``VALUES (...), (...)`` clauses in ``cleaned_sql``."""
    fanout = 1
    n = len(cleaned_sql)
    for m in re.finditer(r"\bVALUES\s*\(", cleaned_sql, re.IGNORECASE):
        pos = m.end() - 1
        tuples = 0
        while pos < n and cleaned_sql[pos] == "(":
            close = _find_matching_paren(cleaned_sql, pos)
            if close == -1:
                break
            tuples += 1
            pos = close + 1
            while pos < n and cleaned_sql[pos].isspace():
                pos += 1
            if pos < n and cleaned_sql[pos] == ",":
                pos += 1
                while pos < n and cleaned_sql[pos].isspace():
                    pos += 1
                continue
            break
        if tuples > 1:
            fanout = min(1_000_000, fanout * tuples)
    return fanout


def _max_sql_single_quoted_literal_bytes(sql: str) -> int:
    """Return the UTF-8 byte length of the largest single-quoted string literal in ``sql``."""
    _, max_lit_b = _strip_sql_literals_and_measure(sql)
    return max_lit_b


def _estimate_union_fanout(cleaned_sql: str) -> int:
    """Estimate multiplicative row fanout across parenthesized CTE/subquery UNION branches."""
    fanout = 1
    n = len(cleaned_sql)
    i = 0
    while i < n:
        if cleaned_sql[i] == "(":
            close = _find_matching_paren(cleaned_sql, i)
            if close != -1:
                inner = cleaned_sql[i + 1 : close]
                # Count top-level UNION keywords inside this parenthesized subquery/CTE body
                top_unions = 0
                depth = 0
                j = 0
                m_len = len(inner)
                while j < m_len:
                    ch = inner[j]
                    if ch == "(":
                        depth += 1
                        j += 1
                        continue
                    if ch == ")" and depth > 0:
                        depth -= 1
                        j += 1
                        continue
                    if depth == 0:
                        mu = _KW_UNION_RE.match(inner, j)
                        if mu and (j == 0 or not (inner[j - 1].isalnum() or inner[j - 1] == "_")):
                            top_unions += 1
                            j = mu.end()
                            continue
                    j += 1
                if top_unions >= 1:
                    fanout = min(1_000_000, fanout * (top_unions + 1))
        i += 1
    return fanout


def _compute_query_generator_caps(cleaned_sql: str, max_reg_rows: int = 1) -> Tuple[int, int, int, int, bool]:
    """Compute ``(gen_call_cap, printf_cap, lit_param_cap, synthetic_fanout, is_cartesian_mat)`` for a SQL query."""
    has_with = bool(re.search(r"\bWITH\b", cleaned_sql, re.IGNORECASE))
    has_recursive = _has_recursive_cte(cleaned_sql)
    has_from = bool(re.search(r"\bFROM\b", cleaned_sql, re.IGNORECASE))
    has_group_by = bool(re.search(r"\bGROUP\s+BY\b", cleaned_sql, re.IGNORECASE))
    has_over = bool(re.search(r"\bOVER\s*\(", cleaned_sql, re.IGNORECASE))
    has_order_by = bool(re.search(r"\bORDER\s+BY\b", cleaned_sql, re.IGNORECASE))
    has_distinct = bool(re.search(r"\bDISTINCT\b", cleaned_sql, re.IGNORECASE))
    has_values = bool(re.search(r"\bVALUES\s*\(", cleaned_sql, re.IGNORECASE))
    has_union = bool(re.search(r"\b(?:UNION|INTERSECT|EXCEPT)\b", cleaned_sql, re.IGNORECASE))
    has_in_select = bool(re.search(r"\bIN\s*\(\s*SELECT\b", cleaned_sql, re.IGNORECASE))
    has_multi_source = _has_multi_source_from(cleaned_sql)
    has_subquery_from = bool(re.search(r"\bFROM\s*\(", cleaned_sql, re.IGNORECASE))
    has_subquery = has_subquery_from or bool(re.search(r"\(\s*SELECT\b", cleaned_sql, re.IGNORECASE))
    values_fanout = _estimate_values_fanout(cleaned_sql)
    union_fanout = _estimate_union_fanout(cleaned_sql) if has_union else 1
    synthetic_fanout = min(
        1_000_000,
        values_fanout * (union_fanout if (union_fanout > 1 and has_multi_source) else 1),
    )

    gen_cap = _MAX_SQLITE_BLOB_BYTES
    printf_cap = _MAX_SQLITE_SIMPLE_PRINTF_BYTES
    lit_param_cap = _MAX_SQLITE_BLOB_BYTES
    # C2d: Treat UNION/EXCEPT/INTERSECT, IN (SELECT ...), and WITH alongside GROUP BY/ORDER BY/OVER/DISTINCT as full row materializers
    has_row_materializer = (
        has_group_by
        or has_over
        or has_order_by
        or has_distinct
        or has_union
        or has_in_select
        or has_with
    )
    has_agg_materializer = bool(_SQL_AGG_MATERIALIZER_RE.search(cleaned_sql))
    has_materializer = has_row_materializer or has_agg_materializer or has_values or has_union
    is_cartesian_mat = bool(
        (has_multi_source and (has_with or has_subquery or has_materializer))
        or (values_fanout >= 2 and (has_multi_source or has_row_materializer))
    )

    # C1d & C2a: Tighten per-call generator ceiling when multiple generator calls, JSON mutators,
    # or repeated column references (substr/CAST/lower/etc.) appear so col_ref_count * gen_size <= 4 MiB
    gen_call_count = len(_SQL_AMP_GENERATOR_RE.findall(cleaned_sql))
    has_json_mutator = bool(_SQL_JSON_MUTATOR_RE.search(cleaned_sql))
    if gen_call_count >= 2 or has_json_mutator:
        printf_cap = min(printf_cap, _MAX_SQLITE_MULTI_GEN_PRINTF_BYTES)
        gen_cap = min(gen_cap, _MAX_SQLITE_MULTI_GEN_PRINTF_BYTES)
    if gen_call_count >= 1:
        max_col_refs = _max_generator_col_ref_count(cleaned_sql)
        eff_gen_mult = max(1, max_col_refs, gen_call_count)
        if eff_gen_mult >= 2:
            col_ref_cap = max(4096, _MAX_SQLITE_FANOUT_TOTAL_BYTES // eff_gen_mult)
            gen_cap = min(gen_cap, col_ref_cap)
            printf_cap = min(printf_cap, col_ref_cap)

    # C1a: Dynamically tighten generator ceiling when combined with || concatenation operators
    total_concat_ops = cleaned_sql.count("||")
    if total_concat_ops >= 1:
        concat_peak = max(2, (total_concat_ops * (total_concat_ops + 3)) // 2)
        concat_gen_cap = max(4096, _MAX_SQLITE_CONCAT_BUDGET_BYTES // concat_peak)
        gen_cap = min(gen_cap, concat_gen_cap)
        printf_cap = min(printf_cap, concat_gen_cap)

    # Cap printf/format & generator calls to <= 1 MiB on WITH / GROUP BY / OVER / ORDER BY / DISTINCT / multi-FROM queries
    if has_with or has_row_materializer or has_multi_source or has_subquery:
        printf_cap = min(printf_cap, _MAX_SQLITE_COMPLEX_PRINTF_BYTES)
        gen_cap = min(gen_cap, _MAX_SQLITE_COMPLEX_PRINTF_BYTES)

    # Multi-source joins/CTEs + GROUP BY / OVER / ORDER BY / DISTINCT / VALUES / UNION -> <= 256 KiB single-call cap
    if has_multi_source and (has_with or has_subquery or has_materializer):
        gen_cap = min(gen_cap, _MAX_SQLITE_JOIN_GEN_CALL_BYTES)
        printf_cap = min(printf_cap, _MAX_SQLITE_JOIN_GEN_CALL_BYTES)

    # VALUES Cartesian / multi-row fanout joined with CTEs, subqueries, or materializers -> <= 64 KiB & fanout-scaled cap
    if has_values and (has_multi_source or has_row_materializer):
        gen_cap = min(gen_cap, _MAX_SQLITE_VALUES_JOIN_GEN_CALL_BYTES)
        printf_cap = min(printf_cap, _MAX_SQLITE_VALUES_JOIN_GEN_CALL_BYTES)
    if synthetic_fanout >= 2 and (
        has_multi_source or has_with or has_subquery or has_row_materializer
    ):
        fanout_cap = max(256, _MAX_SQLITE_FANOUT_TOTAL_BYTES // synthetic_fanout)
        gen_cap = min(gen_cap, fanout_cap)
        printf_cap = min(printf_cap, fanout_cap)

    # C1c & C2c/d: Under ANY row materializer or recursive CTE, cap params, literals, & generators <= 64 KiB
    if has_row_materializer or has_recursive:
        gen_cap = min(gen_cap, _MAX_SQLITE_MAT_LITERAL_PARAM_BYTES)
        printf_cap = min(printf_cap, _MAX_SQLITE_MAT_LITERAL_PARAM_BYTES)
        lit_param_cap = min(lit_param_cap, _MAX_SQLITE_MAT_LITERAL_PARAM_BYTES)

    # RT11-C3 & C2c: Recursive CTE combined with ANY materializer (UNION, UNION ALL, INTERSECT,
    # EXCEPT, GROUP BY, OVER, ORDER BY, DISTINCT, IN (SELECT)) -> strict 256 B cap under
    # UNION/GROUP BY/DISTINCT (and <= 4 KiB under secondary materializers) to defeat disk spill.
    has_rec_strict_mat = has_union or has_group_by or has_distinct
    has_rec_any_mat = has_rec_strict_mat or has_over or has_order_by or has_in_select
    if has_recursive and has_rec_strict_mat:
        gen_cap = min(gen_cap, _MAX_SQLITE_RECURSIVE_STRICT_MAT_BYTES)
        printf_cap = min(printf_cap, _MAX_SQLITE_RECURSIVE_STRICT_MAT_BYTES)
        lit_param_cap = min(lit_param_cap, _MAX_SQLITE_RECURSIVE_STRICT_MAT_BYTES)
    elif has_recursive and has_rec_any_mat:
        gen_cap = min(gen_cap, _MAX_SQLITE_RECURSIVE_MAT_BYTES)
        printf_cap = min(printf_cap, _MAX_SQLITE_RECURSIVE_MAT_BYTES)
        lit_param_cap = min(lit_param_cap, _MAX_SQLITE_RECURSIVE_MAT_BYTES)

    if is_cartesian_mat:
        lit_param_cap = min(lit_param_cap, gen_cap)

    # C2d: Row-scale materializer cap (min(64 KiB, 2 MiB // max_table_rows)) to defeat UNION/IN/GROUP BY disk spills
    if (has_from or has_multi_source or has_with or has_subquery) and max_reg_rows >= 2 and has_materializer:
        reg_cap = max(1024, _MAX_SQLITE_MAT_ROW_BUDGET_BYTES // max(1, max_reg_rows))
        gen_cap = min(gen_cap, reg_cap)
        printf_cap = min(printf_cap, reg_cap)
        if has_row_materializer or is_cartesian_mat:
            lit_param_cap = min(lit_param_cap, reg_cap)

    return gen_cap, printf_cap, lit_param_cap, synthetic_fanout, is_cartesian_mat


_DUCKDB_BLOCKED_SQL_RE = re.compile(
    r"\b(?:COPY|ATTACH|DETACH|INSTALL|LOAD|EXPORT|IMPORT|PRAGMA|SET|CALL|"
    r"CREATE|DROP|INSERT|UPDATE|DELETE|ALTER|TRUNCATE|VACUUM|REPLACE|"
    r"READ_CSV|READ_CSV_AUTO|READ_JSON|READ_JSON_AUTO|READ_TEXT|READ_BLOB|"
    r"READ_PARQUET|PARQUET_SCAN|GLOB|HTTPFS)\b",
    re.IGNORECASE,
)


def _strip_sql_strings_and_comments(sql: str) -> str:
    """Replaces SQL string literals and comments with spaces for safe statement inspection."""
    out: List[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            out.append(" ")
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i = min(n, i + 2)
            out.append(" ")
            continue
        if ch in ("'", '"'):
            q = ch
            i += 1
            while i < n:
                if sql[i] == q:
                    if i + 1 < n and sql[i + 1] == q:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _coerce_finite_int(raw: Any, default: int, *, min_val: int = 1, max_val: Optional[int] = None, label: str = "value") -> int:
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ValueError(f"{label} must be a finite integer, not bool")
    try:
        fv = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be a finite integer: {raw!r}") from exc
    if not math.isfinite(fv):
        raise ValueError(f"{label} must be finite, got {raw!r}")
    iv = int(fv)
    if iv < min_val:
        iv = min_val
    if max_val is not None and iv > max_val:
        iv = max_val
    return iv


def _coerce_finite_float(raw: Any, default: float, *, min_val: float = 0.01, max_val: float = 300.0, label: str = "value") -> float:
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ValueError(f"{label} must be a finite float, not bool")
    try:
        fv = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be a finite float: {raw!r}") from exc
    if not math.isfinite(fv):
        raise ValueError(f"{label} must be finite, got {raw!r}")
    return max(min_val, min(max_val, fv))


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _sanitize_sql_name(raw: str, prefix: str = "t") -> str:
    cleaned = _IDENT_CLEAN_RE.sub("_", str(raw or "").strip()).strip("_")
    if not cleaned:
        cleaned = f"{prefix}_table"
    if cleaned[0].isdigit():
        cleaned = f"{prefix}_{cleaned}"
    if cleaned.lower() in ("main", "temp", "sqlite_master", "sqlite_schema", "sqlite_temp_master"):
        cleaned = f"{prefix}_{cleaned}"
    return cleaned


class OfflineSqlEngine:
    """
    Zero-dependency offline SQLite query engine supporting strict read-only
    external SQLite attachment, in-memory ``TabularDataset`` SQL tables,
    CTEs, window functions, timeout guards, and row-cap truncation.
    """

    def __init__(
        self,
        read_only: bool = True,
        timeout_sec: float = 10.0,
        max_rows: int = 10000,
        db_path: Optional[str] = None,
    ) -> None:
        self.read_only: bool = bool(read_only)
        self.timeout_sec: float = _coerce_finite_float(timeout_sec, 10.0, min_val=0.01, max_val=300.0, label="timeout_sec")
        self.max_rows: int = _coerce_finite_int(max_rows, 10000, min_val=1, max_val=1_000_000, label="max_rows")
        self._closed: bool = False
        self._lock = threading.RLock()
        self._attached_dbs: Dict[str, Dict[str, Any]] = {}
        self._registered_datasets: Dict[str, TabularDataset] = {}
        self._registered_max_cell_bytes: Dict[str, int] = {}
        self._authorizer_mode: str = "off"  # "off" | "ro" | "rw_sandbox"
        self._enforce_authorizer: bool = False
        self._query_saw_recursive: bool = False
        self._query_alloc_bytes: int = 0
        self._query_gen_call_cap: int = _MAX_SQLITE_BLOB_BYTES
        self._query_printf_cap: int = _MAX_SQLITE_BLOB_BYTES

        # URI-enabled private in-memory database allows ATTACH DATABASE 'file:...?mode=ro'
        self._conn: Optional[sqlite3.Connection] = sqlite3.connect(
            "file::memory:",
            uri=True,
            check_same_thread=False,
        )
        # Register a single flag-gated authorizer once (Python 3.9 rejects set_authorizer(None)).
        self._conn.set_authorizer(self._build_readonly_authorizer())
        # Override zeroblob / randomblob / printf / format / replace / hex / quote / json_* /
        # jsonb* / group_concat / json_group_* / jsonb_group_* with per-call AND per-query
        # cumulative 16 MiB memory-capped UDFs/aggregates so RAM amplification DoS queries fail
        # safely across SQLite 3.34 through 3.45+ (including without sqlite3.Connection.setlimit).
        if hasattr(self._conn, "setlimit") and hasattr(sqlite3, "SQLITE_LIMIT_LENGTH"):
            self._conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_SQLITE_BLOB_BYTES)

        def _remaining_bytes() -> int:
            return max(0, _MAX_SQLITE_BLOB_BYTES - self._query_alloc_bytes)

        def _charge_bytes(n_bytes: int, label: str) -> None:
            self._query_alloc_bytes += n_bytes
            if self._query_alloc_bytes > _MAX_SQLITE_BLOB_BYTES:
                raise ValueError(
                    f"{label} cumulative query allocation ({self._query_alloc_bytes} bytes) blocked: "
                    f"exceeds safe memory cap ({_MAX_SQLITE_BLOB_BYTES} bytes)."
                )

        def _charge_query_alloc(out_val: Any, label: str) -> Any:
            if out_val is None:
                return out_val
            n_bytes = len(out_val) if isinstance(out_val, (bytes, bytearray, memoryview)) else _utf8_byte_len(str(out_val))
            _charge_bytes(n_bytes, label)
            return out_val

        def _wrap_udf(fn, label: str, *, is_printf: bool = False, use_gen_cap: bool = True):
            def _wrapped(*args: Any):
                remaining = _remaining_bytes()
                if use_gen_cap:
                    per_call = self._query_printf_cap if is_printf else self._query_gen_call_cap
                    eff_cap = min(remaining, per_call)
                else:
                    eff_cap = remaining
                res = fn(*args, max_bytes=eff_cap)
                return _charge_query_alloc(res, label)
            return _wrapped

        class _EngineGroupConcat(_BoundedGroupConcat):
            _charge_cb = staticmethod(_charge_bytes)
            _remaining_cb = staticmethod(_remaining_bytes)

        class _EngineJsonGroupArray(_BoundedJsonGroupArray):
            _charge_cb = staticmethod(_charge_bytes)
            _remaining_cb = staticmethod(_remaining_bytes)
            _label = "json_group_array()"

        class _EngineJsonGroupObject(_BoundedJsonGroupObject):
            _charge_cb = staticmethod(_charge_bytes)
            _remaining_cb = staticmethod(_remaining_bytes)
            _label = "json_group_object()"

        class _EngineJsonbGroupArray(_BoundedJsonGroupArray):
            _charge_cb = staticmethod(_charge_bytes)
            _remaining_cb = staticmethod(_remaining_bytes)
            _label = "jsonb_group_array()"

        class _EngineJsonbGroupObject(_BoundedJsonGroupObject):
            _charge_cb = staticmethod(_charge_bytes)
            _remaining_cb = staticmethod(_remaining_bytes)
            _label = "jsonb_group_object()"

        self._conn.create_function("zeroblob", 1, _wrap_udf(_safe_sqlite_zeroblob, "zeroblob()"))
        self._conn.create_function("randomblob", 1, _wrap_udf(_safe_sqlite_randomblob, "randomblob()"))
        self._conn.create_function("printf", -1, _wrap_udf(_safe_sqlite_printf, "printf()", is_printf=True))
        self._conn.create_function("format", -1, _wrap_udf(_safe_sqlite_printf, "format()", is_printf=True))
        self._conn.create_function("concat", -1, _wrap_udf(_safe_sqlite_concat, "concat()"))
        self._conn.create_function("concat_ws", -1, _wrap_udf(_safe_sqlite_concat_ws, "concat_ws()"))
        self._conn.create_function("replace", 3, _wrap_udf(_safe_sqlite_replace, "replace()"))
        self._conn.create_function("hex", 1, _wrap_udf(_safe_sqlite_hex, "hex()"))
        self._conn.create_function("quote", 1, _wrap_udf(_safe_sqlite_quote, "quote()"))
        self._conn.create_function("json_quote", 1, _wrap_udf(_safe_sqlite_json_quote, "json_quote()"))
        self._conn.create_function("json_array", -1, _wrap_udf(_safe_sqlite_json_array, "json_array()"))
        self._conn.create_function("json_object", -1, _wrap_udf(_safe_sqlite_json_object, "json_object()"))
        self._conn.create_function("json_set", -1, _wrap_udf(_safe_sqlite_json_set, "json_set()"))
        self._conn.create_function("json_insert", -1, _wrap_udf(_safe_sqlite_json_insert, "json_insert()"))
        self._conn.create_function("json_replace", -1, _wrap_udf(_safe_sqlite_json_replace, "json_replace()"))
        self._conn.create_function("json_remove", -1, _wrap_udf(_safe_sqlite_json_remove, "json_remove()"))
        self._conn.create_function("json_patch", 2, _wrap_udf(_safe_sqlite_json_patch, "json_patch()"))
        self._conn.create_function("json_pretty", -1, _wrap_udf(_safe_sqlite_json_pretty, "json_pretty()"))
        self._conn.create_function("json_array_length", 1, _wrap_udf(_safe_sqlite_json_array_length, "json_array_length()", use_gen_cap=False))
        self._conn.create_function("json_array_length", 2, _wrap_udf(_safe_sqlite_json_array_length, "json_array_length()", use_gen_cap=False))
        # SQLite 3.45+ JSONB overrides sharing the exact same cumulative 16 MiB per-query budget
        self._conn.create_function("jsonb", 1, _wrap_udf(_safe_sqlite_jsonb, "jsonb()"))
        self._conn.create_function("jsonb_array", -1, _wrap_udf(_safe_sqlite_json_array, "jsonb_array()"))
        self._conn.create_function("jsonb_object", -1, _wrap_udf(_safe_sqlite_json_object, "jsonb_object()"))
        self._conn.create_function("jsonb_set", -1, _wrap_udf(_safe_sqlite_json_set, "jsonb_set()"))
        self._conn.create_function("jsonb_insert", -1, _wrap_udf(_safe_sqlite_json_insert, "jsonb_insert()"))
        self._conn.create_function("jsonb_replace", -1, _wrap_udf(_safe_sqlite_json_replace, "jsonb_replace()"))
        self._conn.create_function("jsonb_patch", 2, _wrap_udf(_safe_sqlite_json_patch, "jsonb_patch()"))
        self._conn.create_function("jsonb_remove", -1, _wrap_udf(_safe_sqlite_json_remove, "jsonb_remove()"))
        self._conn.create_aggregate("group_concat", 1, _EngineGroupConcat)
        self._conn.create_aggregate("group_concat", 2, _EngineGroupConcat)
        self._conn.create_aggregate("json_group_array", 1, _EngineJsonGroupArray)
        self._conn.create_aggregate("json_group_object", 2, _EngineJsonGroupObject)
        self._conn.create_aggregate("jsonb_group_array", 1, _EngineJsonbGroupArray)
        self._conn.create_aggregate("jsonb_group_object", 2, _EngineJsonbGroupObject)
        if self.read_only:
            self._conn.execute("PRAGMA query_only = ON")

        if db_path:
            self.attach_sqlite_db(db_path, read_only=self.read_only)

    def __enter__(self) -> "OfflineSqlEngine":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _ensure_open(self) -> sqlite3.Connection:
        if self._closed or self._conn is None:
            raise RuntimeError("OfflineSqlEngine connection is closed.")
        return self._conn

    @property
    def attached_databases(self) -> Dict[str, Dict[str, Any]]:
        return {k: dict(v) for k, v in self._attached_dbs.items()}

    @property
    def registered_tables(self) -> List[str]:
        return list(self._registered_datasets.keys())

    def set_read_only(self, read_only: bool) -> None:
        """Toggles default query-only enforcement (read-only attached DBs remain VFS mode=ro)."""
        with self._lock:
            conn = self._ensure_open()
            self.read_only = bool(read_only)
            self._authorizer_mode = "off"
            self._enforce_authorizer = False
            conn.execute(f"PRAGMA query_only = {'ON' if self.read_only else 'OFF'}")

    def attach_sqlite_db(
        self,
        path: str,
        read_only: bool = True,
        alias: Optional[str] = None,
    ) -> str:
        """
        Attaches an external SQLite database file to this session.
        When ``read_only=True`` (the strict default), opens via SQLite URI
        ``?mode=ro`` AND keeps ``PRAGMA query_only = ON``.
        """
        with self._lock:
            conn = self._ensure_open()
            if not path or not os.path.isfile(path):
                raise FileNotFoundError(f"SQLite database not found: {path}")

            abs_path = os.path.abspath(path)
            stem = os.path.splitext(os.path.basename(abs_path))[0]
            base_alias = _sanitize_sql_name(alias or stem, prefix="db")
            final_alias = base_alias
            idx = 2
            while final_alias in self._attached_dbs or final_alias.lower() in ("main", "temp"):
                final_alias = f"{base_alias}_{idx}"
                idx += 1

            uri_base = pathlib.Path(abs_path).as_uri()
            self._authorizer_mode = "off"
            self._enforce_authorizer = False
            try:
                conn.execute("PRAGMA query_only = OFF")
                if read_only:
                    try:
                        conn.execute(f"ATTACH DATABASE ? AS {_quote_ident(final_alias)}", (uri_base + "?mode=ro",))
                    except sqlite3.Error as exc:
                        log_suppressed(
                            _logger,
                            f"Standard mode=ro attach failed for {abs_path}; retrying immutable=1",
                            exc,
                        )
                        conn.execute(
                            f"ATTACH DATABASE ? AS {_quote_ident(final_alias)}",
                            (uri_base + "?mode=ro&immutable=1",),
                        )
                else:
                    conn.execute(f"ATTACH DATABASE ? AS {_quote_ident(final_alias)}", (uri_base + "?mode=rw",))
            finally:
                conn.execute(f"PRAGMA query_only = {'ON' if self.read_only else 'OFF'}")

            self._attached_dbs[final_alias] = {
                "path": abs_path,
                "read_only": bool(read_only),
            }
            return final_alias

    def detach_sqlite_db(self, alias: str) -> bool:
        """Detaches a previously attached external SQLite database."""
        with self._lock:
            conn = self._ensure_open()
            if alias not in self._attached_dbs:
                return False
            self._authorizer_mode = "off"
            self._enforce_authorizer = False
            try:
                conn.execute("PRAGMA query_only = OFF")
                conn.execute(f"DETACH DATABASE {_quote_ident(alias)}")
                self._attached_dbs.pop(alias, None)
                return True
            finally:
                if self.read_only:
                    conn.execute("PRAGMA query_only = ON")

    @staticmethod
    def _infer_sqlite_affinity(dataset: TabularDataset, col_idx: int, col_name: str) -> str:
        col_type = dataset.col_types.get(col_name, "text")
        if col_type == "boolean":
            return "INTEGER"
        if col_type != "numeric":
            return "TEXT"

        has_val = False
        all_ints = True
        for row in dataset.rows:
            if col_idx >= len(row):
                continue
            v = row[col_idx]
            if TabularDataset._is_missing_value(v) or isinstance(v, bool):
                continue
            if isinstance(v, int):
                if v < _SQLITE_INT64_MIN or v > _SQLITE_INT64_MAX:
                    return "TEXT"
                has_val = True
                continue
            if isinstance(v, float):
                if not math.isfinite(v):
                    continue
                has_val = True
                if not v.is_integer() or v < _SQLITE_INT64_MIN or v > _SQLITE_INT64_MAX:
                    all_ints = False
                    break
                continue
            if isinstance(v, str):
                s = v.replace(",", "").strip()
                try:
                    fv = float(s)
                    if not math.isfinite(fv):
                        continue
                    has_val = True
                    if "." in s or "e" in s.lower() or not fv.is_integer():
                        all_ints = False
                        break
                    iv = int(s)
                    if iv < _SQLITE_INT64_MIN or iv > _SQLITE_INT64_MAX:
                        return "TEXT"
                except ValueError:
                    all_ints = False
                    break
        return "INTEGER" if (has_val and all_ints) else "REAL"

    @staticmethod
    def _coerce_cell_for_sqlite(val: Any, affinity: str) -> Any:
        if TabularDataset._is_missing_value(val):
            return None
        if isinstance(val, bool):
            return 1 if val else 0
        if affinity == "INTEGER":
            if isinstance(val, int):
                return val if (_SQLITE_INT64_MIN <= val <= _SQLITE_INT64_MAX) else str(val)
            fv = TabularDataset._to_float_or_none(val)
            if fv is not None:
                if fv.is_integer():
                    iv = int(round(fv))
                    return iv if (_SQLITE_INT64_MIN <= iv <= _SQLITE_INT64_MAX) else str(iv)
                return fv
            return str(val)
        if affinity == "REAL":
            fv = TabularDataset._to_float_or_none(val)
            if fv is not None:
                return fv
            return str(val)
        return str(val)

    def register_dataset(self, name: str, dataset: TabularDataset) -> str:
        """
        Loads a ``TabularDataset`` into an in-memory SQLite table with clean
        ``INTEGER`` / ``REAL`` / ``TEXT`` column affinities for offline SQL queries.
        """
        conn = self._ensure_open()
        if dataset is None:
            raise ValueError("dataset cannot be None")

        table_name = _sanitize_sql_name(name or dataset.name or "dataset", prefix="ds")
        cols = list(dataset.columns) or ["col_1"]
        affinities = [self._infer_sqlite_affinity(dataset, idx, c) for idx, c in enumerate(cols)]

        # Deduplicate sanitized column names if needed
        seen_cols: Dict[str, int] = {}
        clean_cols: List[str] = []
        for c in cols:
            c_str = str(c).strip() or "col"
            cnt = seen_cols.get(c_str.lower(), 0)
            if cnt > 0:
                clean_cols.append(f"{c_str}_{cnt + 1}")
            else:
                clean_cols.append(c_str)
            seen_cols[c_str.lower()] = cnt + 1

        col_defs = ", ".join(f"{_quote_ident(c)} {aff}" for c, aff in zip(clean_cols, affinities))
        placeholders = ", ".join("?" for _ in clean_cols)
        q_table = _quote_ident(table_name)

        rows_prepared: List[Tuple[Any, ...]] = []
        max_cell_b = 0
        for row in dataset.rows:
            vals = []
            for idx, aff in enumerate(affinities):
                raw_v = row[idx] if idx < len(row) else None
                coerced = self._coerce_cell_for_sqlite(raw_v, aff)
                if isinstance(coerced, str):
                    cb = _utf8_byte_len(coerced)
                    if cb > max_cell_b:
                        max_cell_b = cb
                elif isinstance(coerced, (bytes, bytearray, memoryview)):
                    if len(coerced) > max_cell_b:
                        max_cell_b = len(coerced)
                vals.append(coerced)
            rows_prepared.append(tuple(vals))

        with self._lock:
            self._authorizer_mode = "off"
            self._enforce_authorizer = False
            try:
                conn.execute("PRAGMA query_only = OFF")
                conn.execute(f"DROP TABLE IF EXISTS main.{q_table}")
                conn.execute(f"CREATE TABLE main.{q_table} ({col_defs})")
                if rows_prepared:
                    conn.executemany(
                        f"INSERT INTO main.{q_table} VALUES ({placeholders})",
                        rows_prepared,
                    )
                conn.commit()
            finally:
                if self.read_only:
                    conn.execute("PRAGMA query_only = ON")

            self._registered_datasets[table_name] = dataset
            self._registered_max_cell_bytes[table_name] = max_cell_b
            return table_name

    def sync_datasets(self, datasets: Dict[str, TabularDataset]) -> List[str]:
        """Registers all provided datasets into in-memory SQLite tables."""
        registered: List[str] = []
        for name, ds in (datasets or {}).items():
            if ds is not None:
                registered.append(self.register_dataset(name, ds))
        return registered

    def clear_datasets(self) -> None:
        """Drops all registered in-memory dataset tables cleanly (zero cross-project bleed)."""
        if self._closed or self._conn is None:
            self._registered_datasets.clear()
            self._registered_max_cell_bytes.clear()
            return
        conn = self._conn
        self._enforce_authorizer = False
        try:
            conn.execute("PRAGMA query_only = OFF")
            for tbl_name in list(self._registered_datasets.keys()):
                conn.execute(f"DROP TABLE IF EXISTS main.{_quote_ident(tbl_name)}")
            conn.commit()
        finally:
            if self.read_only:
                conn.execute("PRAGMA query_only = ON")
        self._registered_datasets.clear()
        self._registered_max_cell_bytes.clear()

    def _build_readonly_authorizer(self):
        def _authorizer(action: int, arg1: Any, arg2: Any, dbname: Any, source: Any) -> int:
            mode = self._authorizer_mode
            if mode == "off" and not self._enforce_authorizer:
                return sqlite3.SQLITE_OK

            if action == _SQLITE_RECURSIVE:
                self._query_saw_recursive = True

            # Always block SQL-level ATTACH / DETACH and load_extension even in RW sandbox mode
            # so queries cannot create/modify arbitrary SQLite files anywhere on disk.
            if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and str(arg2 or "").strip().lower() == "load_extension":
                return sqlite3.SQLITE_DENY

            if mode == "rw_sandbox":
                if action == sqlite3.SQLITE_PRAGMA:
                    pragma_name = str(arg1 or "").strip().lower()
                    if pragma_name in ("writable_schema", "query_only"):
                        return sqlite3.SQLITE_DENY
                # Respect per-database read-only flag on individually attached DBs
                if dbname and dbname in self._attached_dbs and self._attached_dbs[dbname].get("read_only"):
                    if action not in _READ_ONLY_ALLOWED_ACTIONS:
                        return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            # Strict Read-Only mode ("ro")
            if action in _READ_ONLY_ALLOWED_ACTIONS:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_PRAGMA:
                pragma_name = str(arg1 or "").strip().lower()
                # Allow read-only introspection pragmas only (no assignment arg2)
                if pragma_name in _READ_ONLY_PRAGMAS and (
                    pragma_name != "query_only" or arg2 is None
                ):
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_DENY

        return _authorizer

    def _has_any_readonly_lock(self) -> bool:
        if self.read_only:
            return True
        return False

    def execute_query(
        self,
        sql: str,
        *,
        timeout_sec: Optional[float] = None,
        max_rows: Optional[int] = None,
        params: Optional[Sequence[Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executes a SQL query with progress-handler timeout enforcement, row-cap
        truncation, and strict read-only protection when enabled.
        """
        with self._lock:
            conn = self._ensure_open()
            raw_sql = "" if sql is None else str(sql)
            if "\x00" in raw_sql:
                return {
                    "ok": False,
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "truncated": False,
                    "elapsed_ms": 0.0,
                    "error": "SQL query contains forbidden NUL byte (\\x00).",
                    "dataset": None,
                }
            if not raw_sql.isascii():
                try:
                    raw_sql.encode("utf-8")
                except UnicodeEncodeError as exc:
                    return {
                        "ok": False,
                        "columns": [],
                        "rows": [],
                        "row_count": 0,
                        "truncated": False,
                        "elapsed_ms": 0.0,
                        "error": f"SQL query contains invalid UTF-8 / lone surrogate characters: {exc}",
                        "dataset": None,
                    }
            def _param_err(msg: str) -> Dict[str, Any]:
                return {
                    "ok": False,
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "truncated": False,
                    "elapsed_ms": 0.0,
                    "error": msg,
                    "dataset": None,
                }

            def _check_param_val(label: str, val: Any) -> Optional[str]:
                if isinstance(val, str):
                    if len(val) > _MAX_SQLITE_SINGLE_SIMPLE_PARAM_BYTES:
                        return (
                            f"SQL parameter {label} ({len(val)} chars) exceeds safe single-parameter cap "
                            f"({_MAX_SQLITE_SINGLE_SIMPLE_PARAM_BYTES} bytes)."
                        )
                    if "\x00" in val:
                        return f"SQL parameter {label} contains forbidden NUL byte (\\x00)."
                    if not val.isascii():
                        try:
                            val.encode("utf-8")
                        except UnicodeEncodeError as exc:
                            return f"SQL parameter {label} contains invalid UTF-8 / lone surrogate characters: {exc}"
                elif isinstance(val, (bytes, bytearray, memoryview)):
                    if len(val) > _MAX_SQLITE_SINGLE_SIMPLE_PARAM_BYTES:
                        return (
                            f"SQL parameter {label} ({len(val)} bytes) exceeds safe single-parameter cap "
                            f"({_MAX_SQLITE_SINGLE_SIMPLE_PARAM_BYTES} bytes)."
                        )
                elif isinstance(val, int) and not isinstance(val, bool):
                    if val < _SQLITE_INT64_MIN or val > _SQLITE_INT64_MAX:
                        return (
                            f"SQL parameter {label} integer {val} exceeds signed 64-bit SQLite range "
                            f"[{_SQLITE_INT64_MIN}, {_SQLITE_INT64_MAX}]."
                        )
                return None

            if params is not None:
                if isinstance(params, dict):
                    if len(params) > _MAX_SQLITE_PARAM_REFS:
                        return _param_err(
                            f"Query blocked: bound parameter count ({len(params)} > "
                            f"{_MAX_SQLITE_PARAM_REFS} max) exceeds safe VDBE memory limit."
                        )
                    for p_key, p_val in params.items():
                        if isinstance(p_key, str):
                            if "\x00" in p_key:
                                return _param_err(f"SQL parameter key {p_key!r} contains forbidden NUL byte (\\x00).")
                            if not p_key.isascii():
                                try:
                                    p_key.encode("utf-8")
                                except UnicodeEncodeError as exc:
                                    return _param_err(
                                        f"SQL parameter key {p_key!r} contains invalid UTF-8 / lone surrogate characters: {exc}"
                                    )
                        else:
                            return _param_err(f"SQL dict parameter key must be str, got {type(p_key).__name__}.")
                        v_err = _check_param_val(repr(p_key), p_val)
                        if v_err is not None:
                            return _param_err(v_err)
                else:
                    try:
                        if isinstance(params, (list, tuple)):
                            if len(params) > _MAX_SQLITE_PARAM_REFS:
                                return _param_err(
                                    f"Query blocked: bound parameter count ({len(params)} > "
                                    f"{_MAX_SQLITE_PARAM_REFS} max) exceeds safe VDBE memory limit."
                                )
                            param_iter = list(params)
                        else:
                            param_iter = []
                            for p_item in params:
                                param_iter.append(p_item)
                                if len(param_iter) > _MAX_SQLITE_PARAM_REFS:
                                    return _param_err(
                                        f"Query blocked: bound parameter count (>{_MAX_SQLITE_PARAM_REFS} max) "
                                        "exceeds safe VDBE memory limit."
                                    )
                    except TypeError as exc:
                        return _param_err(f"Invalid SQL params container: {exc}")
                    for p_idx, p_val in enumerate(param_iter):
                        v_err = _check_param_val(str(p_idx), p_val)
                        if v_err is not None:
                            return _param_err(v_err)
                    params = param_iter
            query = raw_sql.strip()
            if not query:
                return {
                    "ok": False,
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "truncated": False,
                    "elapsed_ms": 0.0,
                    "error": "SQL query is empty.",
                    "dataset": None,
                }

            cleaned_for_caps, max_lit_b, total_lit_b, lit_count = _strip_sql_literals_with_totals(query)
            struct_err = _check_vdbe_structural_limits(cleaned_for_caps)
            if struct_err is not None:
                return _param_err(struct_err)
            cte_amp_err = _check_recursive_cte_amplification(query, cleaned=cleaned_for_caps)
            if cte_amp_err is not None:
                return {
                    "ok": False,
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "truncated": False,
                    "elapsed_ms": 0.0,
                    "error": cte_amp_err,
                    "dataset": None,
                }

            max_reg_rows = max((len(ds.rows) for ds in self._registered_datasets.values()), default=1)
            if self._attached_dbs and max_reg_rows < 128:
                max_reg_rows = 128
            max_reg_cell_bytes = max(self._registered_max_cell_bytes.values(), default=0)
            gen_cap, printf_cap, lit_param_cap, synthetic_fanout, is_cartesian_mat = _compute_query_generator_caps(
                cleaned_for_caps, max_reg_rows=max_reg_rows
            )

            # C1a: Full-query || OP_Concat & repeated column/param guard across SELECT/WHERE/HAVING/ORDER BY/GROUP BY/ON
            concat_err = _check_full_query_concat_amplification(
                query,
                cleaned_for_caps,
                params,
                max_lit_bytes=max_lit_b,
                max_reg_cell_bytes=max_reg_cell_bytes,
                gen_cap=gen_cap,
                printf_cap=printf_cap,
            )
            if concat_err is not None:
                return _param_err(concat_err)

            # RT10-C2 & C1c: Bound VDBE projections/func-calls/param-refs/GROUP BY terms, single & weighted
            # parameter/literal bytes, and materializer (GROUP BY/ORDER BY/OVER/DISTINCT/UNION/IN/WITH/RECURSIVE) caps
            vdbe_err = _check_vdbe_complexity_and_param_budget(
                cleaned_for_caps,
                params,
                max_lit_bytes=max_lit_b,
                total_lit_bytes=total_lit_b,
                lit_count=lit_count,
                lit_param_cap=lit_param_cap,
                synthetic_fanout=synthetic_fanout,
                is_cartesian_mat=is_cartesian_mat,
            )
            if vdbe_err is not None:
                return _param_err(vdbe_err)

            try:
                eff_timeout = _coerce_finite_float(
                    self.timeout_sec if timeout_sec is None else timeout_sec,
                    self.timeout_sec,
                    min_val=0.01,
                    max_val=300.0,
                    label="timeout_sec",
                )
                eff_max_rows = _coerce_finite_int(
                    self.max_rows if max_rows is None else max_rows,
                    self.max_rows,
                    min_val=1,
                    max_val=1_000_000,
                    label="max_rows",
                )
            except ValueError as exc:
                return {
                    "ok": False,
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "truncated": False,
                    "elapsed_ms": 0.0,
                    "error": str(exc),
                    "dataset": None,
                }

            enforce_ro = self._has_any_readonly_lock()

            has_recursive_query = _has_recursive_cte(cleaned_for_caps)
            self._query_saw_recursive = has_recursive_query
            start_t = time.perf_counter()
            deadline = time.monotonic() + eff_timeout
            timed_out = [False]
            tick_capped = [False]
            vm_ticks = [0]

            def _progress_handler() -> int:
                vm_ticks[0] += 1
                if self._query_saw_recursive and vm_ticks[0] > _MAX_SQLITE_RECURSIVE_VM_TICKS:
                    tick_capped[0] = True
                    timed_out[0] = True
                    return 1
                if time.monotonic() >= deadline:
                    timed_out[0] = True
                    return 1
                return 0

            self._query_alloc_bytes = 0
            self._query_gen_call_cap = gen_cap
            self._query_printf_cap = printf_cap
            self._authorizer_mode = "off"
            self._enforce_authorizer = False
            conn.execute(f"PRAGMA query_only = {'ON' if enforce_ro else 'OFF'}")
            self._authorizer_mode = "ro" if enforce_ro else "rw_sandbox"
            self._enforce_authorizer = enforce_ro
            conn.set_progress_handler(_progress_handler, 200)

            try:
                cur = conn.cursor()
                if params is not None:
                    cur.execute(query, params)
                else:
                    cur.execute(query)

                columns = [desc[0] for desc in (cur.description or [])]
                truncated = False
                rows: List[List[Any]] = []
                if columns:
                    fetched_bytes = 0
                    row_limit = eff_max_rows + 1
                    while len(rows) < row_limit:
                        batch = cur.fetchmany(min(64, row_limit - len(rows)))
                        if not batch:
                            break
                        for rec in batch:
                            row_list = list(rec)
                            for cell in row_list:
                                if isinstance(cell, (bytes, bytearray, memoryview)):
                                    fetched_bytes += len(cell)
                                elif isinstance(cell, str):
                                    fetched_bytes += _utf8_byte_len(cell)
                                else:
                                    fetched_bytes += 8
                            if fetched_bytes > _MAX_SQLITE_BLOB_BYTES:
                                raise ValueError(
                                    f"Query result blocked: cumulative fetched output ({fetched_bytes} bytes) "
                                    f"exceeds safe memory cap ({_MAX_SQLITE_BLOB_BYTES} bytes)."
                                )
                            rows.append(row_list)
                    if len(rows) > eff_max_rows:
                        truncated = True
                        rows = rows[:eff_max_rows]
                elif not enforce_ro:
                    conn.commit()

                elapsed_ms = (time.perf_counter() - start_t) * 1000.0
                result_ds = TabularDataset("SQL_Result", columns, rows) if columns else None
                return {
                    "ok": True,
                    "columns": columns,
                    "rows": rows,
                    "row_count": len(rows),
                    "truncated": truncated,
                    "elapsed_ms": round(elapsed_ms, 3),
                    "error": None,
                    "dataset": result_ds,
                }
            except (
                sqlite3.Error,
                sqlite3.Warning,
                OverflowError,
                ValueError,
                TypeError,
                UnicodeEncodeError,
            ) as exc:
                elapsed_ms = (time.perf_counter() - start_t) * 1000.0
                if tick_capped[0]:
                    err_msg = (
                        f"Query timed out: recursive CTE exceeded safe VM step budget "
                        f"({_MAX_SQLITE_RECURSIVE_VM_TICKS * 200:,} instructions)."
                    )
                elif timed_out[0]:
                    err_msg = f"Query timed out after {eff_timeout:.2f}s."
                else:
                    err_msg = str(exc)
                log_suppressed(_logger, "SQL query execution failed", exc)
                return {
                    "ok": False,
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "truncated": False,
                    "elapsed_ms": round(elapsed_ms, 3),
                    "error": err_msg,
                    "dataset": None,
                }
            finally:
                self._query_gen_call_cap = _MAX_SQLITE_BLOB_BYTES
                self._query_printf_cap = _MAX_SQLITE_BLOB_BYTES
                self._authorizer_mode = "off"
                self._enforce_authorizer = False
                self._query_saw_recursive = False
                try:
                    conn.set_progress_handler(None, 0)
                except sqlite3.Error as exc:
                    log_suppressed(_logger, "SQLite handler cleanup warning", exc)

    def execute_query_paged(
        self,
        sql: str,
        page: int = 1,
        page_size: int = 500,
        timeout_sec: float = 10.0,
        params: Optional[Sequence[Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executes a streaming paginated SELECT query with SQLite ``LIMIT`` / ``OFFSET``
        and a ``has_more`` lookahead probe (``LIMIT page_size + 1``) so 1M-row SQLite
        databases browse smoothly without exhausting RAM. Preserves strict read-only lock.
        """
        try:
            eff_page = _coerce_finite_int(page, 1, min_val=1, max_val=10_000_000, label="page")
            eff_page_size = _coerce_finite_int(page_size, 500, min_val=1, max_val=100000, label="page_size")
            eff_timeout = _coerce_finite_float(
                self.timeout_sec if timeout_sec is None else timeout_sec,
                self.timeout_sec,
                min_val=0.01,
                max_val=300.0,
                label="timeout_sec",
            )
        except ValueError as exc:
            return {
                "ok": False,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "page": 1,
                "page_size": 500,
                "offset": 0,
                "has_more": False,
                "has_prev": False,
                "truncated": False,
                "elapsed_ms": 0.0,
                "error": str(exc),
                "dataset": None,
            }
        offset = (eff_page - 1) * eff_page_size

        raw_sql_unstripped = "" if sql is None else str(sql)
        if "\x00" in raw_sql_unstripped:
            return {
                "ok": False,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "page": eff_page,
                "page_size": eff_page_size,
                "offset": offset,
                "has_more": False,
                "has_prev": eff_page > 1,
                "truncated": False,
                "elapsed_ms": 0.0,
                "error": "SQL query contains forbidden NUL byte (\\x00).",
                "dataset": None,
            }
        try:
            raw_sql_unstripped.encode("utf-8")
        except UnicodeEncodeError as exc:
            return {
                "ok": False,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "page": eff_page,
                "page_size": eff_page_size,
                "offset": offset,
                "has_more": False,
                "has_prev": eff_page > 1,
                "truncated": False,
                "elapsed_ms": 0.0,
                "error": f"SQL query contains invalid UTF-8 / lone surrogate characters: {exc}",
                "dataset": None,
            }
        raw_sql = raw_sql_unstripped.strip()
        if not raw_sql:
            return {
                "ok": False,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "page": eff_page,
                "page_size": eff_page_size,
                "offset": offset,
                "has_more": False,
                "has_prev": eff_page > 1,
                "truncated": False,
                "elapsed_ms": 0.0,
                "error": "SQL query is empty.",
                "dataset": None,
            }

        # Strip trailing semicolons while checking whether the query is a SELECT/WITH/VALUES
        stripped_sql = raw_sql.rstrip("; \t\r\n")
        # Skip leading SQL line/block comments when inspecting the leading statement verb
        lead_check = re.sub(r"^(?:\s*(?:--[^\n]*\n|/\*[\s\S]*?\*/))+", "", stripped_sql).lstrip()
        lead_word = lead_check.split(None, 1)[0].upper() if lead_check else ""

        if lead_word not in ("SELECT", "WITH", "VALUES"):
            # Delegate non-SELECT statements directly so strict read-only lock / authorizer handles them cleanly
            res = self.execute_query(raw_sql, timeout_sec=eff_timeout, max_rows=eff_page_size, params=params)
            res["page"] = eff_page
            res["page_size"] = eff_page_size
            res["offset"] = offset
            res["has_more"] = False
            res["has_prev"] = eff_page > 1
            return res

        # Put newlines around stripped_sql so a trailing `-- comment` cannot comment out `)`!
        paged_sql = (
            f"SELECT * FROM (\n{stripped_sql}\n) AS _mw_paged_sub "
            f"LIMIT {eff_page_size + 1} OFFSET {offset}"
        )
        res = self.execute_query(
            paged_sql,
            timeout_sec=eff_timeout,
            max_rows=eff_page_size + 1,
            params=params,
        )
        if not res["ok"]:
            res["page"] = eff_page
            res["page_size"] = eff_page_size
            res["offset"] = offset
            res["has_more"] = False
            res["has_prev"] = eff_page > 1
            return res

        rows = res["rows"]
        has_more = len(rows) > eff_page_size
        if has_more:
            rows = rows[:eff_page_size]
        columns = res["columns"]
        paged_ds = TabularDataset("SQL_Result", columns, rows) if columns else None
        return {
            "ok": True,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "page": eff_page,
            "page_size": eff_page_size,
            "offset": offset,
            "has_more": has_more,
            "has_prev": eff_page > 1,
            "truncated": has_more,
            "elapsed_ms": res["elapsed_ms"],
            "error": None,
            "dataset": paged_ds,
        }

    def attach_parquet_duckdb(
        self,
        parquet_path: str,
        *,
        table_name: Optional[str] = None,
        max_rows: int = 5000,
    ) -> Dict[str, Any]:
        """
        Optional offline Parquet reader delegating cleanly to local ``duckdb`` (MIT)
        when installed and registering the loaded slice into this SQL session.
        Returns a clean informative result dict when ``duckdb`` is absent.
        """
        res = attach_parquet_duckdb(parquet_path, table_name=table_name, max_rows=max_rows)
        if res.get("ok") and res.get("dataset") is not None:
            registered = self.register_dataset(res["table_name"], res["dataset"])
            res["table_name"] = registered
        return res

    def explain_query(self, sql: str, timeout_sec: Optional[float] = None) -> Dict[str, Any]:
        """Executes ``EXPLAIN QUERY PLAN`` for a SQL query without mutating data."""
        clean = str(sql or "").strip()
        if not clean:
            return self.execute_query("")
        lead_check = re.sub(r"^(?:\s*(?:--[^\n]*\n|/\*[\s\S]*?\*/))+", "", clean).lstrip()
        if not lead_check.upper().startswith("EXPLAIN"):
            clean = f"EXPLAIN QUERY PLAN {clean}"
        return self.execute_query(clean, timeout_sec=timeout_sec)

    def get_schema(self) -> List[Dict[str, Any]]:
        """Introspects all attached SQLite databases, tables, views, columns, types, and row counts."""
        conn = self._ensure_open()
        self._enforce_authorizer = False
        schema: List[Dict[str, Any]] = []

        cur = conn.cursor()
        cur.execute("PRAGMA database_list")
        dbs = cur.fetchall()
        for _, db_name, db_file in dbs:
            q_db = _quote_ident(db_name)
            is_ro = (
                self._attached_dbs[db_name]["read_only"]
                if db_name in self._attached_dbs
                else self.read_only
            )
            tables_info: List[Dict[str, Any]] = []
            try:
                cur.execute(
                    f"SELECT name, type FROM {q_db}.sqlite_master "
                    "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
                    "ORDER BY name"
                )
                entries = cur.fetchall()
            except sqlite3.Error as exc:
                log_suppressed(_logger, f"Failed reading sqlite_master for {db_name}", exc)
                entries = []

            for tbl_name, tbl_type in entries:
                q_tbl = _quote_ident(tbl_name)
                cols_meta: List[Dict[str, Any]] = []
                try:
                    cur.execute(f"PRAGMA {q_db}.table_info({q_tbl})")
                    for row in cur.fetchall():
                        cols_meta.append({
                            "name": str(row[1]),
                            "type": str(row[2] or "ANY"),
                            "notnull": bool(row[3]),
                            "pk": bool(row[5]),
                        })
                except sqlite3.Error as exc:
                    log_suppressed(_logger, f"Failed table_info for {db_name}.{tbl_name}", exc)

                row_count: Optional[int] = None
                try:
                    cur.execute(f"SELECT COUNT(*) FROM {q_db}.{q_tbl}")
                    cnt_row = cur.fetchone()
                    row_count = int(cnt_row[0]) if cnt_row else 0
                except sqlite3.Error as exc:
                    log_suppressed(_logger, f"Failed row count for {db_name}.{tbl_name}", exc)

                tables_info.append({
                    "name": str(tbl_name),
                    "type": str(tbl_type),
                    "row_count": row_count,
                    "columns": cols_meta,
                })

            schema.append({
                "database": str(db_name),
                "path": str(db_file or ":memory:"),
                "read_only": bool(is_ro),
                "tables": tables_info,
            })

        return schema

    def close(self) -> None:
        """Closes the SQLite session connection cleanly (idempotent)."""
        if self._closed:
            return
        self._closed = True
        if self._conn is not None:
            self._enforce_authorizer = False
            try:
                self._conn.set_progress_handler(None, 0)
                self._conn.close()
            except sqlite3.Error as exc:
                log_suppressed(_logger, "Error closing OfflineSqlEngine SQLite connection", exc)
            finally:
                self._conn = None
        self._attached_dbs.clear()
        self._registered_datasets.clear()
        self._registered_max_cell_bytes.clear()


def attach_parquet_duckdb(
    parquet_path: str,
    *,
    table_name: Optional[str] = None,
    query: Optional[str] = None,
    max_rows: int = 5000,
) -> Dict[str, Any]:
    """
    Queries a local ``.parquet`` file offline via optional ``duckdb`` (MIT License).
    Never accesses the network; returns a clean informative message when ``duckdb``
    is not installed or when the target file does not exist.
    """
    if not parquet_path or not os.path.isfile(parquet_path):
        return {
            "ok": False,
            "available": False,
            "engine": "duckdb",
            "table_name": "",
            "columns": [],
            "rows": [],
            "row_count": 0,
            "dataset": None,
            "message": f"Parquet file not found: {parquet_path!r}",
            "error": f"Parquet file not found: {parquet_path!r}",
        }

    abs_path = os.path.abspath(parquet_path)
    stem = os.path.splitext(os.path.basename(abs_path))[0]
    safe_tbl = _sanitize_sql_name(table_name or stem, prefix="pq")

    try:
        import duckdb
    except ImportError as exc:
        log_suppressed(_logger, "Optional duckdb package is not installed for Parquet queries", exc)
        msg = (
            "Optional 'duckdb' package (MIT License) is not installed. "
            "Install locally with `pip install duckdb` to query offline Parquet files directly."
        )
        return {
            "ok": False,
            "available": False,
            "engine": "duckdb",
            "table_name": safe_tbl,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "dataset": None,
            "message": msg,
            "error": msg,
        }

    try:
        eff_limit = _coerce_finite_int(max_rows, 5000, min_val=1, max_val=100_000, label="max_rows")
    except ValueError as exc:
        return {
            "ok": False,
            "available": True,
            "engine": "duckdb",
            "table_name": safe_tbl,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "dataset": None,
            "message": str(exc),
            "error": str(exc),
        }

    # Strictly validate custom DuckDB queries BEFORE opening DuckDB to block COPY TO,
    # ATTACH, INSTALL, LOAD, multi-statement injection, and external file/network access.
    user_query = str(query).strip() if query and str(query).strip() else ""
    if user_query:
        unquoted = _strip_sql_strings_and_comments(user_query).strip().rstrip(";").strip()
        if ";" in unquoted:
            err = "DuckDB sandbox blocks multi-statement SQL queries."
            return {
                "ok": False,
                "available": True,
                "engine": "duckdb",
                "table_name": safe_tbl,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "dataset": None,
                "message": err,
                "error": err,
            }
        lead_verb = unquoted.split(None, 1)[0].upper() if unquoted else ""
        if lead_verb not in ("SELECT", "WITH", "EXPLAIN", "DESCRIBE", "SUMMARIZE"):
            err = f"DuckDB sandbox permits read-only SELECT/WITH/EXPLAIN queries only (blocked: {lead_verb!r})."
            return {
                "ok": False,
                "available": True,
                "engine": "duckdb",
                "table_name": safe_tbl,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "dataset": None,
                "message": err,
                "error": err,
            }
        blocked = _DUCKDB_BLOCKED_SQL_RE.search(unquoted)
        if blocked:
            err = f"DuckDB sandbox blocked forbidden operation/keyword: {blocked.group(0).upper()}"
            return {
                "ok": False,
                "available": True,
                "engine": "duckdb",
                "table_name": safe_tbl,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "dataset": None,
                "message": err,
                "error": err,
            }

    start_t = time.perf_counter()
    con = None
    try:
        con = duckdb.connect(database=":memory:")
        if user_query:
            # Materialize the bounded Parquet slice into an in-memory TEMP TABLE first,
            # then disable external access and extension loading before executing user SQL!
            con.execute(
                f"CREATE TEMP TABLE {_quote_ident(safe_tbl)} AS SELECT * FROM read_parquet(?) LIMIT {eff_limit}",
                [abs_path],
            )
            for lock_stmt in (
                "SET enable_external_access = false",
                "SET allow_community_extensions = false",
                "SET allow_unsigned_extensions = false",
            ):
                try:
                    con.execute(lock_stmt)
                except Exception as lock_exc:
                    log_suppressed(_logger, f"DuckDB sandbox setting skipped ({lock_stmt})", lock_exc)
            cur = con.execute(user_query)
        else:
            cur = con.execute(
                f"SELECT * FROM read_parquet(?) LIMIT {eff_limit}",
                [abs_path],
            )
        columns = [str(d[0]) for d in (cur.description or [])]
        fetched = cur.fetchmany(eff_limit + 1)
        truncated = len(fetched) > eff_limit
        if truncated:
            fetched = fetched[:eff_limit]
        rows = [list(r) for r in fetched]
        elapsed_ms = (time.perf_counter() - start_t) * 1000.0
        ds = TabularDataset(safe_tbl, columns, rows) if columns else None
        return {
            "ok": True,
            "available": True,
            "engine": "duckdb",
            "table_name": safe_tbl,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "elapsed_ms": round(elapsed_ms, 3),
            "dataset": ds,
            "message": f"Loaded {len(rows):,} row(s) from '{os.path.basename(abs_path)}' via local DuckDB.",
            "error": None,
        }
    except Exception as exc:
        log_suppressed(_logger, f"DuckDB Parquet query failed for {abs_path}", exc)
        return {
            "ok": False,
            "available": True,
            "engine": "duckdb",
            "table_name": safe_tbl,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "dataset": None,
            "message": f"DuckDB Parquet query error: {exc}",
            "error": str(exc),
        }
    finally:
        if con is not None:
            try:
                con.close()
            except Exception as exc:
                log_suppressed(_logger, "Error closing DuckDB connection", exc)


# =============================================================================
# Qt + Headless UI Panel (SqlStudioPanel)
# =============================================================================
if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    _QWidget = QtWidgets.QWidget
    _QVBoxLayout = QtWidgets.QVBoxLayout
    _QHBoxLayout = QtWidgets.QHBoxLayout
    _QLabel = QtWidgets.QLabel
    _QPushButton = QtWidgets.QPushButton
    _QCheckBox = QtWidgets.QCheckBox
    _QComboBox = QtWidgets.QComboBox
    _QTextEdit = QtWidgets.QTextEdit
    _QTableWidget = QtWidgets.QTableWidget
    _QTableWidgetItem = QtWidgets.QTableWidgetItem
    _QTreeWidget = QtWidgets.QTreeWidget
    _QTreeWidgetItem = QtWidgets.QTreeWidgetItem
    _QSplitter = QtWidgets.QSplitter
    _QFileDialog = QtWidgets.QFileDialog
    _QMessageBox = QtWidgets.QMessageBox
    _QHeaderView = QtWidgets.QHeaderView
    _Qt = QtCore.Qt
    _QFont = QtGui.QFont
else:
    class _HeadlessSignalFallback:
        def __init__(self) -> None:
            self._cbs: List[Any] = []

        def connect(self, cb: Any) -> None:
            if callable(cb):
                self._cbs.append(cb)

        def emit(self, *args: Any, **kwargs: Any) -> None:
            for cb in list(self._cbs):
                cb(*args, **kwargs)

    class _HeadlessTreeItem:
        def __init__(self, values: Optional[Sequence[str]] = None) -> None:
            self._values = [str(v) for v in (values or [])]
            self._children: List["_HeadlessTreeItem"] = []
            self._data: Dict[int, Any] = {}
            self._expanded = False

        def text(self, col: int = 0) -> str:
            return self._values[col] if 0 <= col < len(self._values) else ""

        def addChild(self, child: "_HeadlessTreeItem") -> None:
            self._children.append(child)

        def childCount(self) -> int:
            return len(self._children)

        def child(self, idx: int) -> Optional["_HeadlessTreeItem"]:
            return self._children[idx] if 0 <= idx < len(self._children) else None

        def setData(self, col: int, role: int, value: Any) -> None:
            self._data[(col, role)] = value

        def data(self, col: int, role: int) -> Any:
            return self._data.get((col, role))

        def setExpanded(self, val: bool) -> None:
            self._expanded = bool(val)

    class _HeadlessWidget:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._signals: Dict[str, _HeadlessSignalFallback] = {}
            self._stylesheet: str = ""
            self._text: str = args[0] if (args and isinstance(args[0], str)) else ""
            self._checked: bool = False
            self._enabled: bool = True
            self._combo_items: List[str] = []
            self._combo_idx: int = -1
            self._rows: int = 0
            self._cols: int = 0
            self._cells: Dict[Tuple[int, int], Any] = {}
            self._headers: List[str] = []
            self._top_items: List[_HeadlessTreeItem] = []

        def __getattr__(self, name: str) -> Any:
            if name.startswith("_"):
                raise AttributeError(name)
            if name in (
                "clicked",
                "stateChanged",
                "toggled",
                "itemDoubleClicked",
                "textChanged",
                "currentTextChanged",
                "currentIndexChanged",
            ):
                if name not in self._signals:
                    self._signals[name] = _HeadlessSignalFallback()
                return self._signals[name]
            return lambda *a, **k: self

        def setEnabled(self, flag: bool) -> None:
            self._enabled = bool(flag)

        def isEnabled(self) -> bool:
            return self._enabled

        def addItems(self, items: Sequence[str]) -> None:
            for item in items:
                self._combo_items.append(str(item))
            if self._combo_items and self._combo_idx < 0:
                self._combo_idx = 0
                self._text = self._combo_items[0]

        def currentText(self) -> str:
            if 0 <= self._combo_idx < len(self._combo_items):
                return self._combo_items[self._combo_idx]
            return self._text

        def setCurrentText(self, val: str) -> None:
            s = str(val)
            self._text = s
            if s in self._combo_items:
                self._combo_idx = self._combo_items.index(s)
            if "currentTextChanged" in self._signals:
                self._signals["currentTextChanged"].emit(s)

        def setStyleSheet(self, css: str = "") -> None:
            self._stylesheet = str(css)

        def styleSheet(self) -> str:
            return self._stylesheet

        def setText(self, text: str) -> None:
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setPlainText(self, text: str) -> None:
            self._text = str(text)

        def toPlainText(self) -> str:
            return self._text

        def setChecked(self, val: bool) -> None:
            self._checked = bool(val)

        def isChecked(self) -> bool:
            return self._checked

        def clear(self) -> None:
            self._cells.clear()
            self._rows = 0
            self._cols = 0
            self._top_items.clear()

        def setRowCount(self, n: int) -> None:
            self._rows = int(n)

        def rowCount(self) -> int:
            return self._rows

        def setColumnCount(self, n: int) -> None:
            self._cols = int(n)

        def columnCount(self) -> int:
            return self._cols

        def setHorizontalHeaderLabels(self, labels: Sequence[str]) -> None:
            self._headers = [str(x) for x in labels]

        def setHeaderLabels(self, labels: Sequence[str]) -> None:
            self._headers = [str(x) for x in labels]

        def setItem(self, r: int, c: int, item: Any) -> None:
            self._cells[(r, c)] = item

        def item(self, r: int, c: int) -> Any:
            return self._cells.get((r, c))

        def addTopLevelItem(self, item: _HeadlessTreeItem) -> None:
            self._top_items.append(item)

        def topLevelItemCount(self) -> int:
            return len(self._top_items)

        def topLevelItem(self, idx: int) -> Optional[_HeadlessTreeItem]:
            return self._top_items[idx] if 0 <= idx < len(self._top_items) else None

        def horizontalHeader(self) -> Any:
            return self

        def header(self) -> Any:
            return self

    class _HeadlessMessageBox:
        @staticmethod
        def information(*a: Any, **k: Any) -> None:
            return None

        @staticmethod
        def warning(*a: Any, **k: Any) -> None:
            return None

        @staticmethod
        def critical(*a: Any, **k: Any) -> None:
            return None

    class _HeadlessFileDialog:
        @staticmethod
        def getOpenFileName(*a: Any, **k: Any) -> Tuple[str, str]:
            return ("", "")

        @staticmethod
        def getSaveFileName(*a: Any, **k: Any) -> Tuple[str, str]:
            return ("", "")

    class _HeadlessHeaderView:
        class ResizeMode:
            Interactive = 0
            Stretch = 1
            ResizeToContents = 2

    class _HeadlessQt:
        class Orientation:
            Horizontal = 1
            Vertical = 2

        class ItemDataRole:
            UserRole = 256

    class _HeadlessFont:
        def __init__(self, *a: Any, **k: Any) -> None:
            self._args = a

    _QWidget = _HeadlessWidget
    _QVBoxLayout = _HeadlessWidget
    _QHBoxLayout = _HeadlessWidget
    _QLabel = _HeadlessWidget
    _QPushButton = _HeadlessWidget
    _QCheckBox = _HeadlessWidget
    _QComboBox = _HeadlessWidget
    _QTextEdit = _HeadlessWidget
    _QTableWidget = _HeadlessWidget
    _QTableWidgetItem = _HeadlessWidget
    _QTreeWidget = _HeadlessWidget
    _QTreeWidgetItem = _HeadlessTreeItem
    _QSplitter = _HeadlessWidget
    _QFileDialog = _HeadlessFileDialog
    _QMessageBox = _HeadlessMessageBox
    _QHeaderView = _HeadlessHeaderView
    _Qt = _HeadlessQt
    _QFont = _HeadlessFont


class SqlStudioPanel(_QWidget):
    """
    Offline SQL Studio panel embedding a live schema explorer, SQL editor,
    strict read-only SQLite database attacher, results preview grid, and
    one-click Plot / Booktabs LaTeX / CSV / .xlsx export actions.
    """

    dataset_created = Signal(str, object)
    insert_table_requested = Signal(str)

    def __init__(
        self,
        parent: Any = None,
        engine: Optional[OfflineSqlEngine] = None,
    ) -> None:
        super().__init__(parent)
        self.engine: OfflineSqlEngine = engine or OfflineSqlEngine(read_only=True)
        self._datasets_cache: Dict[str, TabularDataset] = {}
        self._last_result: Optional[Dict[str, Any]] = None
        self._last_dataset: Optional[TabularDataset] = None
        self._last_paged_sql: str = ""
        self._current_page: int = 1
        self._page_size: int = 500
        self._has_more: bool = False
        self._theme_mode: str = "dark"
        self._init_ui()
        self.apply_theme("dark")

    def _init_ui(self) -> None:
        root = _QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Toolbar Row 1: Database & Query Execution
        bar1 = _QHBoxLayout()
        bar1.setSpacing(6)

        self.btn_attach_ro = _QPushButton("🔒 Attach SQLite (Read-Only)")
        self.btn_attach_ro.setToolTip("Attach an external .db/.sqlite/.sqlite3 database in strict read-only mode (?mode=ro)")
        self.btn_attach_ro.clicked.connect(lambda _checked=False: self._on_attach_sqlite_dialog())
        bar1.addWidget(self.btn_attach_ro)

        self.chk_rw_sandbox = _QCheckBox("Read-Write Sandbox")
        self.chk_rw_sandbox.setChecked(False)
        self.chk_rw_sandbox.setToolTip(
            "Unchecked by default (strict ?mode=ro + PRAGMA query_only=ON). "
            "Check ONLY if you intentionally want writable sandbox SQL."
        )
        self.chk_rw_sandbox.stateChanged.connect(lambda _state=0: self._on_rw_sandbox_toggled())
        bar1.addWidget(self.chk_rw_sandbox)

        self.btn_sync_datasets = _QPushButton("🔄 Sync Loaded Datasets")
        self.btn_sync_datasets.setToolTip("Sync all loaded CSV/TSV/Excel/JSON datasets into in-memory SQL tables")
        self.btn_sync_datasets.clicked.connect(lambda _checked=False: self.sync_datasets(self._datasets_cache))
        bar1.addWidget(self.btn_sync_datasets)

        self.btn_run_query = _QPushButton("▶ Run Query")
        self.btn_run_query.setToolTip("Execute SQL query with timeout and row-cap safety guards")
        self.btn_run_query.clicked.connect(lambda _checked=False: self.run_query())
        bar1.addWidget(self.btn_run_query)

        self.btn_explain = _QPushButton("🔍 EXPLAIN Plan")
        self.btn_explain.setToolTip("Inspect SQLite query execution plan (EXPLAIN QUERY PLAN)")
        self.btn_explain.clicked.connect(lambda _checked=False: self.explain_query())
        bar1.addWidget(self.btn_explain)

        bar1.addStretch()
        root.addLayout(bar1)

        # Toolbar Row 2: Downstream Analytics & Publication Export
        bar2 = _QHBoxLayout()
        bar2.setSpacing(6)

        self.btn_send_to_plot = _QPushButton("🎨 Send Result -> Plot")
        self.btn_send_to_plot.setToolTip("Send SQL query output as a new active dataset to Tableau Plot Studio")
        self.btn_send_to_plot.clicked.connect(lambda _checked=False: self.send_result_to_plot())
        bar2.addWidget(self.btn_send_to_plot)

        self.btn_export_latex = _QPushButton("📄 Export Booktabs LaTeX")
        self.btn_export_latex.setToolTip("Generate booktabs LaTeX table from SQL result and insert into manuscript")
        self.btn_export_latex.clicked.connect(lambda _checked=False: self.export_booktabs_latex())
        bar2.addWidget(self.btn_export_latex)

        self.btn_export_csv = _QPushButton("💾 Export CSV")
        self.btn_export_csv.setToolTip("Save SQL query result as UTF-8 CSV")
        self.btn_export_csv.clicked.connect(lambda _checked=False: self._on_export_csv_dialog())
        bar2.addWidget(self.btn_export_csv)

        self.btn_export_xlsx = _QPushButton("📊 Export .xlsx")
        self.btn_export_xlsx.setToolTip("Save SQL query result as native OOXML .xlsx spreadsheet")
        self.btn_export_xlsx.clicked.connect(lambda _checked=False: self._on_export_xlsx_dialog())
        bar2.addWidget(self.btn_export_xlsx)

        bar2.addStretch()
        root.addLayout(bar2)

        # Main Horizontal Splitter: Left Schema Explorer | Right Editor + Results
        h_split = _QSplitter(_Qt.Orientation.Horizontal)

        schema_box = _QWidget()
        schema_layout = _QVBoxLayout(schema_box)
        schema_layout.setContentsMargins(0, 0, 0, 0)
        schema_layout.setSpacing(4)
        self.lbl_schema_title = _QLabel("<b>Schema Explorer</b>")
        schema_layout.addWidget(self.lbl_schema_title)

        self.schema_tree = _QTreeWidget()
        self.schema_tree.setColumnCount(3)
        self.schema_tree.setHeaderLabels(["Object", "Type", "Rows"])
        self.schema_tree.itemDoubleClicked.connect(self._on_schema_item_double_clicked)
        schema_layout.addWidget(self.schema_tree)
        h_split.addWidget(schema_box)

        v_split = _QSplitter(_Qt.Orientation.Vertical)

        editor_box = _QWidget()
        editor_layout = _QVBoxLayout(editor_box)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(4)
        self.lbl_editor_title = _QLabel("<b>Offline SQL Editor (SQLite 3 — Read-Only Default)</b>")
        editor_layout.addWidget(self.lbl_editor_title)

        self.txt_sql_editor = _QTextEdit()
        self.txt_sql_editor.setFont(_QFont("Consolas", 10))
        self.txt_sql_editor.setPlaceholderText(
            "-- Run offline SQL over attached SQLite DBs & loaded datasets:\n"
            "-- SELECT a.*, b.metric, RANK() OVER (ORDER BY b.metric DESC) AS rnk\n"
            "-- FROM table_a a JOIN table_b b ON a.id = b.id;"
        )
        editor_layout.addWidget(self.txt_sql_editor)
        v_split.addWidget(editor_box)

        res_box = _QWidget()
        res_layout = _QVBoxLayout(res_box)
        res_layout.setContentsMargins(0, 0, 0, 0)
        res_layout.setSpacing(4)

        self.lbl_sql_status = _QLabel("Ready (Strict Read-Only Mode: ?mode=ro + PRAGMA query_only=ON).")
        res_layout.addWidget(self.lbl_sql_status)

        # Streaming Pagination Bar (1M-Row Safe SQLite Browsing)
        page_bar = _QHBoxLayout()
        page_bar.setSpacing(6)
        self.btn_prev_page = _QPushButton("◀ Prev Page")
        self.btn_prev_page.setToolTip("Load previous page of SQL results")
        self.btn_prev_page.setEnabled(False)
        self.btn_prev_page.clicked.connect(lambda _checked=False: self.prev_page())
        page_bar.addWidget(self.btn_prev_page)

        self.lbl_page_info = _QLabel("Page 1")
        page_bar.addWidget(self.lbl_page_info)

        self.btn_next_page = _QPushButton("Next Page ▶")
        self.btn_next_page.setToolTip("Load next page of SQL results")
        self.btn_next_page.setEnabled(False)
        self.btn_next_page.clicked.connect(lambda _checked=False: self.next_page())
        page_bar.addWidget(self.btn_next_page)

        self.lbl_page_size = _QLabel("Page Size:")
        page_bar.addWidget(self.lbl_page_size)

        self.cb_page_size = _QComboBox()
        self.cb_page_size.addItems(["100", "250", "500", "1000", "2500"])
        self.cb_page_size.setCurrentText("500")
        self.cb_page_size.setToolTip("Rows fetched per page for streaming SQLite pagination")
        self.cb_page_size.currentTextChanged.connect(lambda txt="500": self.set_page_size(txt))
        page_bar.addWidget(self.cb_page_size)
        page_bar.addStretch()
        res_layout.addLayout(page_bar)

        self.results_table = _QTableWidget()
        self.results_table.setAlternatingRowColors(True)
        self.results_table.horizontalHeader().setSectionResizeMode(_QHeaderView.ResizeMode.Interactive)
        res_layout.addWidget(self.results_table)
        v_split.addWidget(res_box)

        v_split.setSizes([200, 320])
        h_split.addWidget(v_split)
        h_split.setSizes([260, 680])
        root.addWidget(h_split)

        self.refresh_schema_tree()

    def apply_theme(self, theme_name: Any = "dark") -> None:
        """Applies Light, Dark, or Book Sepia styling across all SQL Studio widgets."""
        if isinstance(theme_name, bool):
            mode = normalize_theme_mode(mode=None, dark=theme_name)
        else:
            mode = normalize_theme_mode(mode=str(theme_name or "dark"))
        self._theme_mode = mode
        t = get_theme_tokens(dark=(mode == "dark"), mode=mode)

        if mode == "sepia":
            grid_bg = t["editor_bg"]
            grid_alt = t["surface"]
            hdr_bg = t["bg"]
            editor_bg = t["editor_bg"]
        elif mode == "dark":
            grid_bg = "#0f172a"
            grid_alt = t["surface"]
            hdr_bg = t["surface_alt"]
            editor_bg = "#0f172a"
        else:
            grid_bg = "#ffffff"
            grid_alt = "#f8fafc"
            hdr_bg = t["surface_alt"]
            editor_bg = "#ffffff"

        self.setStyleSheet(
            f"SqlStudioPanel, QWidget {{ background-color: {t['bg']}; color: {t['text']}; }}"
        )
        self.txt_sql_editor.setStyleSheet(
            f"background-color: {editor_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 6px;"
        )
        self.schema_tree.setStyleSheet(
            f"QTreeWidget {{ background-color: {grid_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; }}"
            f"QHeaderView::section {{ background-color: {hdr_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; padding: 4px 6px; font-weight: bold; }}"
        )
        self.results_table.setStyleSheet(
            f"QTableWidget {{ background-color: {grid_bg}; alternate-background-color: {grid_alt}; "
            f"color: {t['text']}; gridline-color: {t['border']}; border: 1px solid {t['border']}; "
            f"selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']}; }}"
            f"QHeaderView::section {{ background-color: {hdr_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; padding: 4px 8px; font-weight: bold; }}"
        )
        self.lbl_sql_status.setStyleSheet(
            f"background-color: {t['surface']}; color: {t['text_muted']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 4px 8px; font-size: 11px;"
        )
        for lbl in (self.lbl_schema_title, self.lbl_editor_title, self.lbl_page_info, self.lbl_page_size):
            lbl.setStyleSheet(f"color: {t['text']}; background: transparent;")
        self.cb_page_size.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 3px 6px;"
        )

        primary_btn = (
            f"QPushButton {{ background-color: {t['accent']}; color: #ffffff; font-weight: bold; "
            f"border: 1px solid {t['accent_pressed']}; padding: 4px 10px; border-radius: 4px; }}"
            f"QPushButton:hover {{ background-color: {t['accent_hover']}; }}"
        )
        success_btn = (
            f"QPushButton {{ background-color: {t['success']}; color: #ffffff; font-weight: bold; "
            f"border: 1px solid {t['border']}; padding: 4px 10px; border-radius: 4px; }}"
        )
        subtle_btn = (
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; font-weight: 600; "
            f"border: 1px solid {t['border']}; padding: 4px 10px; border-radius: 4px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )
        self.btn_attach_ro.setStyleSheet(primary_btn)
        self.btn_run_query.setStyleSheet(success_btn)
        self.btn_send_to_plot.setStyleSheet(success_btn)
        for btn in (
            self.btn_sync_datasets,
            self.btn_explain,
            self.btn_export_latex,
            self.btn_export_csv,
            self.btn_export_xlsx,
            self.btn_prev_page,
            self.btn_next_page,
        ):
            btn.setStyleSheet(subtle_btn)

    def _on_rw_sandbox_toggled(self) -> None:
        rw_enabled = bool(self.chk_rw_sandbox.isChecked())
        self.engine.set_read_only(not rw_enabled)
        mode_lbl = "Read-Write Sandbox (Mutations Allowed on RW DBs)" if rw_enabled else "Strict Read-Only Mode (?mode=ro + PRAGMA query_only=ON)"
        self.lbl_sql_status.setText(f"Mode updated: {mode_lbl}")

    def sync_datasets(self, datasets: Dict[str, TabularDataset]) -> List[str]:
        """Registers all loaded datasets into SQLite tables and refreshes the schema tree."""
        self._datasets_cache = {k: v for k, v in (datasets or {}).items() if v is not None}
        tables = self.engine.sync_datasets(self._datasets_cache)
        self.refresh_schema_tree()
        if tables:
            self.lbl_sql_status.setText(f"Synced {len(tables)} dataset table(s): {', '.join(tables)}")
        else:
            self.lbl_sql_status.setText("No loaded datasets to sync.")
        return tables

    def attach_sqlite_db(self, path: str, read_only: bool = True) -> str:
        """Attaches an external SQLite DB file (strictly read-only by default) and updates schema tree."""
        alias = self.engine.attach_sqlite_db(path, read_only=read_only)
        self.refresh_schema_tree()
        badge = "RO" if read_only else "RW"
        self.lbl_sql_status.setText(f"Attached [{badge}] '{alias}' -> {os.path.basename(path)}")
        return alias

    def refresh_schema_tree(self) -> List[Dict[str, Any]]:
        """Refreshes the Schema Explorer tree with databases, tables, row counts, and columns."""
        schema = self.engine.get_schema()
        self.schema_tree.clear()
        for db in schema:
            badge = "[RO]" if db["read_only"] else "[RW]"
            db_label = f"{db['database']} {badge}"
            db_item = _QTreeWidgetItem([db_label, "database", str(len(db["tables"]))])
            for tbl in db["tables"]:
                rc = "" if tbl["row_count"] is None else f"{tbl['row_count']:,}"
                tbl_item = _QTreeWidgetItem([tbl["name"], tbl["type"], rc])
                full_ref = (
                    f"{_quote_ident(db['database'])}.{_quote_ident(tbl['name'])}"
                    if db["database"] != "main"
                    else _quote_ident(tbl["name"])
                )
                tbl_item.setData(0, _Qt.ItemDataRole.UserRole, full_ref)
                for col in tbl["columns"]:
                    pk_tag = " PK" if col["pk"] else ""
                    col_item = _QTreeWidgetItem([col["name"], f"{col['type']}{pk_tag}", ""])
                    tbl_item.addChild(col_item)
                db_item.addChild(tbl_item)
            self.schema_tree.addTopLevelItem(db_item)
            db_item.setExpanded(True)
        return schema

    def _on_schema_item_double_clicked(self, item: Any, _col: int = 0) -> None:
        if item is None:
            return
        ref = item.data(0, _Qt.ItemDataRole.UserRole)
        if ref:
            self.txt_sql_editor.setPlainText(f"SELECT * FROM {ref} LIMIT 100;")

    def _populate_results_table(self, columns: List[str], rows: List[List[Any]]) -> None:
        self.results_table.clear()
        self.results_table.setColumnCount(len(columns))
        self.results_table.setRowCount(len(rows))
        self.results_table.setHorizontalHeaderLabels([str(c) for c in columns])
        for r_idx, row in enumerate(rows):
            for c_idx in range(len(columns)):
                val = row[c_idx] if c_idx < len(row) and row[c_idx] is not None else ""
                self.results_table.setItem(r_idx, c_idx, _QTableWidgetItem(str(val)))

    def _update_pagination_controls(self) -> None:
        self.btn_prev_page.setEnabled(self._current_page > 1 and bool(self._last_paged_sql))
        self.btn_next_page.setEnabled(bool(self._has_more and self._last_paged_sql))
        more_tag = " (more rows)" if self._has_more else ""
        self.lbl_page_info.setText(f"Page {self._current_page}{more_tag}")

    def set_page_size(self, page_size: Any) -> int:
        """Updates page size for streaming pagination and re-runs page 1 if a query is active."""
        try:
            parsed = max(1, min(100000, int(str(page_size).strip())))
        except (ValueError, TypeError) as exc:
            log_suppressed(_logger, f"Invalid SQL page size value: {page_size!r}", exc)
            parsed = 500
        self._page_size = parsed
        self._current_page = 1
        if self._last_paged_sql:
            self.run_query_paged(self._last_paged_sql, page=1, page_size=self._page_size)
        return self._page_size

    def run_query_paged(
        self,
        sql: Optional[str] = None,
        *,
        page: int = 1,
        page_size: Optional[int] = None,
        timeout_sec: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Executes a streaming paginated SQL query, updates grid and Prev/Next controls."""
        query = self.txt_sql_editor.toPlainText() if sql is None else str(sql)
        eff_page = max(1, int(page or 1))
        eff_size = self._page_size if page_size is None else max(1, int(page_size))
        self._page_size = eff_size
        res = self.engine.execute_query_paged(
            query,
            page=eff_page,
            page_size=eff_size,
            timeout_sec=self.engine.timeout_sec if timeout_sec is None else timeout_sec,
        )
        self._last_result = res
        self._last_dataset = res.get("dataset")
        self._last_paged_sql = query if res.get("ok") else self._last_paged_sql
        self._current_page = int(res.get("page", eff_page))
        self._has_more = bool(res.get("has_more", False))
        self._update_pagination_controls()

        if res["ok"]:
            self._populate_results_table(res["columns"], res["rows"])
            more_note = " • more rows available" if self._has_more else " • end of results"
            self.lbl_sql_status.setText(
                f"Page {self._current_page} ({eff_size}/page): {res['row_count']:,} row(s) × "
                f"{len(res['columns'])} col(s) in {res['elapsed_ms']:.2f} ms{more_note}"
            )
        else:
            self._populate_results_table(["SQL Error"], [[res["error"] or "Unknown SQL error"]])
            self.lbl_sql_status.setText(f"SQL Error ({res['elapsed_ms']:.2f} ms): {res['error']}")
        return res

    def next_page(self) -> Optional[Dict[str, Any]]:
        """Advances to the next page of streaming SQL results if more rows exist."""
        if not self._last_paged_sql or not self._has_more:
            return None
        return self.run_query_paged(
            self._last_paged_sql,
            page=self._current_page + 1,
            page_size=self._page_size,
        )

    def prev_page(self) -> Optional[Dict[str, Any]]:
        """Returns to the previous page of streaming SQL results."""
        if not self._last_paged_sql or self._current_page <= 1:
            return None
        return self.run_query_paged(
            self._last_paged_sql,
            page=self._current_page - 1,
            page_size=self._page_size,
        )

    def run_query(
        self,
        sql: Optional[str] = None,
        *,
        timeout_sec: Optional[float] = None,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Executes SQL from editor (or explicit string), updates grid, and returns result dict."""
        query = self.txt_sql_editor.toPlainText() if sql is None else str(sql)
        res = self.engine.execute_query(query, timeout_sec=timeout_sec, max_rows=max_rows)
        self._last_result = res
        self._last_dataset = res.get("dataset")
        self._last_paged_sql = query if res.get("ok") else ""
        self._current_page = 1
        self._has_more = bool(res.get("truncated", False))
        self._update_pagination_controls()
        if res["ok"]:
            self._populate_results_table(res["columns"], res["rows"])
            trunc_note = f" [TRUNCATED at {res['row_count']:,} rows]" if res["truncated"] else ""
            self.lbl_sql_status.setText(
                f"OK: {res['row_count']:,} row(s) × {len(res['columns'])} col(s) "
                f"in {res['elapsed_ms']:.2f} ms{trunc_note}"
            )
        else:
            self._populate_results_table(["SQL Error"], [[res["error"] or "Unknown SQL error"]])
            self.lbl_sql_status.setText(f"SQL Error ({res['elapsed_ms']:.2f} ms): {res['error']}")
        return res

    def explain_query(self, sql: Optional[str] = None) -> Dict[str, Any]:
        """Runs EXPLAIN QUERY PLAN for the active SQL query and renders plan rows."""
        query = self.txt_sql_editor.toPlainText() if sql is None else str(sql)
        res = self.engine.explain_query(query)
        self._last_result = res
        if res["ok"]:
            self._populate_results_table(res["columns"], res["rows"])
            self.lbl_sql_status.setText(f"EXPLAIN QUERY PLAN ({res['row_count']} step(s), {res['elapsed_ms']:.2f} ms)")
        else:
            self._populate_results_table(["EXPLAIN Error"], [[res["error"] or "EXPLAIN failed"]])
            self.lbl_sql_status.setText(f"EXPLAIN Error: {res['error']}")
        return res

    def send_result_to_plot(self) -> Optional[TabularDataset]:
        """Emits the latest SQL result dataset via ``dataset_created`` for Plot Studio."""
        if self._last_dataset is None:
            self.lbl_sql_status.setText("Run a SELECT query first before sending results to Plot Studio.")
            return None
        ds = TabularDataset(
            self._last_dataset.name or "SQL_Result",
            list(self._last_dataset.columns),
            [list(r) for r in self._last_dataset.rows],
        )
        self.dataset_created.emit(ds.name, ds)
        self.lbl_sql_status.setText(f"Sent '{ds.name}' ({ds.row_count:,} rows) to Plot Studio.")
        return ds

    def export_booktabs_latex(self) -> str:
        """Converts the latest SQL result to Booktabs LaTeX and emits ``insert_table_requested``."""
        if self._last_dataset is None:
            self.lbl_sql_status.setText("Run a SELECT query first before exporting Booktabs LaTeX.")
            return ""
        latex = TableExporter.to_latex(
            self._last_dataset,
            max_rows=50,
            caption="SQL Query Results",
            label="tab:sql_query_results",
        )
        self.insert_table_requested.emit(latex)
        self.lbl_sql_status.setText("Exported Booktabs LaTeX table from SQL query result.")
        return latex

    def export_result_csv(self, output_path: str) -> Optional[str]:
        """Exports the latest SQL result to CSV atomically."""
        if self._last_dataset is None:
            return None
        TabularDataLoader.save_csv(self._last_dataset, output_path)
        self.lbl_sql_status.setText(f"Exported SQL result CSV -> {os.path.basename(output_path)}")
        return output_path

    def export_result_xlsx(self, output_path: str) -> Optional[str]:
        """Exports the latest SQL result to native OOXML ``.xlsx``."""
        if self._last_dataset is None:
            return None
        saved = XlsxExporter.export_datasets_to_xlsx({"SQL_Result": self._last_dataset}, output_path)
        self.lbl_sql_status.setText(f"Exported SQL result .xlsx -> {os.path.basename(saved)}")
        return saved

    def _on_attach_sqlite_dialog(self) -> None:
        path, _ = _QFileDialog.getOpenFileName(
            self,
            "Attach SQLite Database",
            "",
            "SQLite Databases (*.db *.sqlite *.sqlite3);;All Files (*)",
        )
        if not path:
            return
        read_only = not bool(self.chk_rw_sandbox.isChecked())
        try:
            self.attach_sqlite_db(path, read_only=read_only)
        except Exception as exc:
            log_suppressed(_logger, f"Failed attaching SQLite database {path}", exc)
            _QMessageBox.critical(self, "SQLite Attach Error", f"Failed to attach database:\n{exc}")

    def _on_export_csv_dialog(self) -> None:
        if self._last_dataset is None:
            return
        path, _ = _QFileDialog.getSaveFileName(self, "Export SQL Result as CSV", "sql_result.csv", "CSV Files (*.csv)")
        if path:
            try:
                self.export_result_csv(path)
            except Exception as exc:
                log_suppressed(_logger, f"Failed exporting SQL CSV to {path}", exc)
                _QMessageBox.critical(self, "CSV Export Error", str(exc))

    def _on_export_xlsx_dialog(self) -> None:
        if self._last_dataset is None:
            return
        path, _ = _QFileDialog.getSaveFileName(self, "Export SQL Result as .xlsx", "sql_result.xlsx", "Excel Files (*.xlsx)")
        if path:
            try:
                self.export_result_xlsx(path)
            except Exception as exc:
                log_suppressed(_logger, f"Failed exporting SQL .xlsx to {path}", exc)
                _QMessageBox.critical(self, "Excel Export Error", str(exc))

    def shutdown(self) -> None:
        """Closes the embedded SQLite engine cleanly on widget teardown."""
        self.engine.close()

    def closeEvent(self, event: Any) -> None:
        self.shutdown()
        if hasattr(super(), "closeEvent"):
            super().closeEvent(event)


__all__ = ["OfflineSqlEngine", "SqlStudioPanel", "attach_parquet_duckdb"]
