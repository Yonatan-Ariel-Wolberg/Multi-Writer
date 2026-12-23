"""
Multi-Writer — Offline SQLite SQL Studio Engine & Interactive Panel
======================================================================
Module:       multi_writer.data_studio.sql_studio
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (sqlite3, pathlib, time, re); optional PySide6 via ui.qt_compat

Purpose:
    Provides an offline, zero-dependency SQL Studio over both external SQLite
    databases (``.db``, ``.sqlite``, ``.sqlite3``) and loaded in-memory
    ``TabularDataset`` tables (CSV/TSV/Excel/JSON). Supports multi-table ``JOIN``,
    CTEs (``WITH`` / ``WITH RECURSIVE``), window functions (``RANK() OVER``),
    ``GROUP BY`` / ``HAVING``, and ``EXPLAIN QUERY PLAN``.

Key Invariants & Design Notes:
    - **Strict Read-Only Default**: ``attach_sqlite_db(path, read_only=True)``
      attaches external SQLite files strictly via URI ``?mode=ro`` (with
      ``immutable=1`` fallback for read-only filesystems), enforces
      ``PRAGMA query_only = ON``, AND installs a read-only SQLite authorizer
      during user queries so clinical/benchmark SQLite DBs can never be mutated
      unless the user explicitly toggles Read-Write Sandbox (``read_only=False``).
    - **Resource Guards**: ``conn.set_progress_handler`` enforces ``timeout_sec``
      (default 10 s) to abort runaway queries cleanly; ``fetchmany(max_rows + 1)``
      caps memory at ``max_rows`` (default 10,000) and reports ``truncated: True``.
    - **Qt + Headless Parity**: ``SqlStudioPanel`` flows through ``ui.qt_compat``
      with full headless stubs and Light / Dark / Book Sepia theme support.
"""

from __future__ import annotations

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
        self._authorizer_mode: str = "off"  # "off" | "ro" | "rw_sandbox"
        self._enforce_authorizer: bool = False

        # URI-enabled private in-memory database allows ATTACH DATABASE 'file:...?mode=ro'
        self._conn: Optional[sqlite3.Connection] = sqlite3.connect(
            "file::memory:",
            uri=True,
            check_same_thread=False,
        )
        # Register a single flag-gated authorizer once (Python 3.9 rejects set_authorizer(None)).
        self._conn.set_authorizer(self._build_readonly_authorizer())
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
        for row in dataset.rows:
            vals = []
            for idx, aff in enumerate(affinities):
                raw_v = row[idx] if idx < len(row) else None
                vals.append(self._coerce_cell_for_sqlite(raw_v, aff))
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

    def _build_readonly_authorizer(self):
        def _authorizer(action: int, arg1: Any, arg2: Any, dbname: Any, source: Any) -> int:
            mode = self._authorizer_mode
            if mode == "off" and not self._enforce_authorizer:
                return sqlite3.SQLITE_OK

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
            query = str(sql or "").strip()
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

            start_t = time.perf_counter()
            deadline = time.monotonic() + eff_timeout
            timed_out = [False]

            def _progress_handler() -> int:
                if time.monotonic() > deadline:
                    timed_out[0] = True
                    return 1
                return 0

            self._authorizer_mode = "off"
            self._enforce_authorizer = False
            conn.execute(f"PRAGMA query_only = {'ON' if enforce_ro else 'OFF'}")
            self._authorizer_mode = "ro" if enforce_ro else "rw_sandbox"
            self._enforce_authorizer = enforce_ro
            conn.set_progress_handler(_progress_handler, 1000)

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
                    fetched = cur.fetchmany(eff_max_rows + 1)
                    if len(fetched) > eff_max_rows:
                        truncated = True
                        fetched = fetched[:eff_max_rows]
                    rows = [list(r) for r in fetched]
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
            except (sqlite3.Error, sqlite3.Warning) as exc:
                elapsed_ms = (time.perf_counter() - start_t) * 1000.0
                if timed_out[0]:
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
                self._authorizer_mode = "off"
                self._enforce_authorizer = False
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

        raw_sql = str(sql or "").strip()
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
