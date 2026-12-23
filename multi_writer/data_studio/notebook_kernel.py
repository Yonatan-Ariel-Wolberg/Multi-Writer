"""
Multi-Writer — Offline Jupyter (.ipynb v4.5) & Persistent Local Python/R/SQL Kernel Engine
======================================================================
Module:       multi_writer.data_studio.notebook_kernel
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (ast, atexit, base64, dataclasses, html, io,
              json, os, pathlib, queue, re, shlex, shutil, sqlite3, subprocess,
              sys, tempfile, threading, time, uuid, weakref)

Purpose:
    Provides an offline, zero-socket, Jupyter nbformat 4.5-compatible notebook
    document engine (``NotebookCell``, ``NotebookDocument``) and persistent local
    execution kernels (``PersistentPythonKernel``, ``PersistentRKernel``):
      - Genuine JupyterLab / VS Code / Quarto ``.ipynb`` v4.5 JSON I/O plus
        bidirectional Markdown / Quarto fenced-chunk conversion.
      - Isolated child-process Python kernel communicating over newline-delimited
        JSON stdin/stdout pipes (zero network ports, zero in-process eval/exec).
      - Persistent variable namespace across cells, automatic stdout/stderr,
        last-expression rich HTML/SVG/DataFrame/dict/list display, automatic
        non-interactive Matplotlib figure capture (SVG + PNG base64), exception
        recovery preserving prior state, wall-time timeout termination, and
        strictly read-only ``%%sql [db_path]`` SQLite query execution.
      - Optional ``PersistentRKernel`` backed by ``Rscript`` with persistent
        ``.RData`` session workspace, ``ls()`` environment inspection, inline
        SVG plot capture, and non-crashing graceful fallback when R is absent.

Key Invariants & Design Notes:
    - Host module contains ZERO in-process ``eval()`` or ``exec()`` calls; all
      user Python code executes inside an isolated child subprocess.
    - External SQLite databases accessed via ``%%sql <db_path>`` are ALWAYS
      opened with RFC-3986 URI ``?mode=ro`` AND ``PRAGMA query_only = ON`` so
      clinical/benchmark databases can never be mutated.
    - All live kernel processes and temporary session directories are tracked in
      weakref registries with an ``atexit`` handler so zero orphan subprocesses
      or temporary directories leak on exit.
"""

from __future__ import annotations

import atexit
import base64
import bdb
from dataclasses import dataclass, field
import html as html_lib
import io
import json
import logging
import os
import pathlib
import platform
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import uuid
import weakref
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write

_logger = get_logger("data_studio.notebook_kernel")

_PROTO_PREFIX = "__MW_NB_RESP__:"
_VALID_CELL_TYPES = frozenset({"code", "markdown", "raw"})
_VALID_LANGUAGES = frozenset({"python", "r", "sql"})
_CELL_ID_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]+")
_FENCE_OPEN_RE = re.compile(
    r"^(?P<indent>[ \t]{0,3})(?P<fence>`{3,}|~{3,})[ \t]*(?P<info>[^\n]*)$"
)
_EXEC_LANG_ALIASES: Dict[str, str] = {
    "python": "python",
    "python3": "python",
    "py": "python",
    "r": "r",
    "sql": "sql",
    "sqlite": "sql",
}

_ACTIVE_PY_KERNELS: "weakref.WeakSet[PersistentPythonKernel]" = weakref.WeakSet()
_ACTIVE_R_KERNELS: "weakref.WeakSet[PersistentRKernel]" = weakref.WeakSet()


def _shutdown_all_registered_kernels() -> None:
    """Best-effort atexit hook terminating any surviving kernel subprocesses and temp dirs."""
    for py_k in list(_ACTIVE_PY_KERNELS):
        try:
            py_k.stop()
        except Exception as exc:
            log_suppressed(_logger, "atexit Python kernel stop failed", exc)
    for r_k in list(_ACTIVE_R_KERNELS):
        try:
            r_k.stop()
        except Exception as exc:
            log_suppressed(_logger, "atexit R kernel stop failed", exc)


atexit.register(_shutdown_all_registered_kernels)


def _new_cell_id() -> str:
    """Return a valid nbformat 4.5 cell identifier ([A-Za-z0-9_-]{1,64})."""
    return f"mw-{uuid.uuid4().hex[:12]}"


def _sanitize_cell_id(raw_id: Any) -> str:
    cleaned = _CELL_ID_SAFE_RE.sub("-", str(raw_id or "").strip()).strip("-")
    if not cleaned:
        return _new_cell_id()
    return cleaned[:64]


def _default_notebook_metadata() -> Dict[str, Any]:
    """Return standards-compliant nbformat 4.5 kernelspec and language_info metadata."""
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    return {
        "kernelspec": {
            "display_name": "Python 3 (Multi-Writer)",
            "language": "python",
            "name": "python3",
        },
        "language_info": {
            "name": "python",
            "version": py_ver,
            "mimetype": "text/x-python",
            "codemirror_mode": {"name": "ipython", "version": 3},
            "pygments_lexer": "ipython3",
            "nbconvert_exporter": "python",
            "file_extension": ".py",
        },
    }


def _to_nb_lines(text: str) -> List[str]:
    """Convert a string into canonical nbformat list-of-lines representation."""
    if not text:
        return []
    return str(text).splitlines(keepends=True)


def _from_nb_lines(value: Any) -> str:
    """Normalize nbformat list-of-lines or scalar string into a single string."""
    if value is None:
        return ""
    if isinstance(value, list):
        return "".join(str(part) for part in value)
    return str(value)


def _serialize_output_for_ipynb(out: Dict[str, Any]) -> Dict[str, Any]:
    """Convert an in-memory output dict into strict nbformat 4.5 JSON schema."""
    otype = str(out.get("output_type", "stream"))
    if otype == "stream":
        name = str(out.get("name", "stdout"))
        if name not in ("stdout", "stderr"):
            name = "stdout"
        return {
            "output_type": "stream",
            "name": name,
            "text": _to_nb_lines(_from_nb_lines(out.get("text", ""))),
        }
    if otype in ("execute_result", "display_data"):
        raw_data = out.get("data") or {}
        serialized_data: Dict[str, Any] = {}
        if isinstance(raw_data, dict):
            for mime, val in raw_data.items():
                mime_s = str(mime)
                if mime_s == "application/json":
                    serialized_data[mime_s] = val
                elif mime_s.startswith("image/") and mime_s != "image/svg+xml":
                    serialized_data[mime_s] = _from_nb_lines(val)
                elif isinstance(val, (str, list)):
                    serialized_data[mime_s] = _to_nb_lines(_from_nb_lines(val))
                else:
                    serialized_data[mime_s] = val
        result: Dict[str, Any] = {
            "output_type": otype,
            "data": serialized_data,
            "metadata": dict(out.get("metadata") or {}),
        }
        if otype == "execute_result":
            ec = out.get("execution_count")
            result["execution_count"] = int(ec) if isinstance(ec, int) else None
        return result
    if otype == "error":
        tb = out.get("traceback") or []
        if isinstance(tb, str):
            tb_list = tb.splitlines()
        elif isinstance(tb, list):
            tb_list = [str(line) for line in tb]
        else:
            tb_list = [str(tb)]
        return {
            "output_type": "error",
            "ename": str(out.get("ename", "Error")),
            "evalue": str(out.get("evalue", "")),
            "traceback": tb_list,
        }
    return dict(out)


def _deserialize_output_from_ipynb(out: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize an nbformat 4.x output dict into in-memory representation."""
    otype = str(out.get("output_type", "stream"))
    if otype == "stream":
        return {
            "output_type": "stream",
            "name": str(out.get("name", "stdout")),
            "text": _from_nb_lines(out.get("text", "")),
        }
    if otype in ("execute_result", "display_data"):
        raw_data = out.get("data") or {}
        norm_data: Dict[str, Any] = {}
        if isinstance(raw_data, dict):
            for mime, val in raw_data.items():
                mime_s = str(mime)
                if mime_s == "application/json":
                    norm_data[mime_s] = val
                elif isinstance(val, list):
                    norm_data[mime_s] = "".join(str(x) for x in val)
                else:
                    norm_data[mime_s] = val
        result: Dict[str, Any] = {
            "output_type": otype,
            "data": norm_data,
            "metadata": dict(out.get("metadata") or {}),
        }
        if otype == "execute_result":
            ec = out.get("execution_count")
            result["execution_count"] = int(ec) if isinstance(ec, int) else None
        return result
    if otype == "error":
        tb = out.get("traceback") or []
        tb_list = [str(x) for x in tb] if isinstance(tb, list) else [str(tb)]
        return {
            "output_type": "error",
            "ename": str(out.get("ename", "Error")),
            "evalue": str(out.get("evalue", "")),
            "traceback": tb_list,
        }
    return dict(out)


def _parse_executable_fence_language(info_str: str) -> Optional[str]:
    """Extract executable cell language from a Markdown/Quarto code fence info string."""
    s = (info_str or "").strip()
    if not s:
        return None
    if s.startswith("{") and "}" in s:
        inner = s[1 : s.index("}")].strip()
        tok = re.split(r"[\s,]+", inner, maxsplit=1)[0].strip().lower()
        return _EXEC_LANG_ALIASES.get(tok)
    tok = re.split(r"[\s,{]+", s, maxsplit=1)[0].strip().lower()
    return _EXEC_LANG_ALIASES.get(tok)


@dataclass
class NotebookCell:
    """Single Jupyter/Quarto notebook cell supporting Python, R, SQL, Markdown, and Raw content."""

    cell_id: str = field(default_factory=_new_cell_id)
    cell_type: str = "code"
    language: str = "python"
    source: str = ""
    outputs: List[Dict[str, Any]] = field(default_factory=list)
    execution_count: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.cell_id = _sanitize_cell_id(self.cell_id)
        ctype = str(self.cell_type or "code").strip().lower()
        self.cell_type = ctype if ctype in _VALID_CELL_TYPES else "code"
        lang = str(self.language or "python").strip().lower()
        self.language = lang if lang in _VALID_LANGUAGES else "python"
        self.source = _from_nb_lines(self.source)
        if not isinstance(self.outputs, list):
            self.outputs = []
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        if self.cell_type != "code":
            self.execution_count = None

    def to_nbformat_dict(self) -> Dict[str, Any]:
        """Serialize this cell to strict Jupyter nbformat 4.5 dictionary schema."""
        meta = dict(self.metadata)
        if self.cell_type == "code" and self.language != "python":
            mw_meta = dict(meta.get("multi_writer") or {})
            mw_meta["language"] = self.language
            meta["multi_writer"] = mw_meta
        payload: Dict[str, Any] = {
            "id": _sanitize_cell_id(self.cell_id),
            "cell_type": self.cell_type,
            "metadata": meta,
            "source": _to_nb_lines(self.source),
        }
        if self.cell_type == "code":
            payload["execution_count"] = (
                int(self.execution_count) if isinstance(self.execution_count, int) else None
            )
            payload["outputs"] = [_serialize_output_for_ipynb(o) for o in self.outputs]
        return payload

    @classmethod
    def from_nbformat_dict(
        cls,
        raw: Dict[str, Any],
        default_language: str = "python",
    ) -> "NotebookCell":
        """Deserialize a single Jupyter nbformat 4.x cell dictionary."""
        ctype = str(raw.get("cell_type", "code")).strip().lower()
        if ctype not in _VALID_CELL_TYPES:
            ctype = "code"
        source = _from_nb_lines(raw.get("source", ""))
        meta = dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), dict) else {}

        lang = default_language
        mw_meta = meta.get("multi_writer")
        if isinstance(mw_meta, dict) and mw_meta.get("language"):
            lang = str(mw_meta["language"]).strip().lower()
        elif meta.get("language"):
            lang = str(meta["language"]).strip().lower()
        elif isinstance(meta.get("vscode"), dict) and meta["vscode"].get("languageId"):
            vlang = str(meta["vscode"]["languageId"]).strip().lower()
            lang = _EXEC_LANG_ALIASES.get(vlang, lang)
        elif ctype == "code" and source.lstrip().lower().startswith("%%sql"):
            lang = "sql"

        if lang not in _VALID_LANGUAGES:
            lang = "python"

        raw_outputs = raw.get("outputs") if ctype == "code" else []
        outputs: List[Dict[str, Any]] = []
        if isinstance(raw_outputs, list):
            for item in raw_outputs:
                if isinstance(item, dict):
                    outputs.append(_deserialize_output_from_ipynb(item))

        ec = raw.get("execution_count") if ctype == "code" else None
        if ec is not None:
            try:
                ec = int(ec)
            except (TypeError, ValueError) as exc:
                log_suppressed(_logger, "Invalid cell execution_count coerced to None", exc)
                ec = None

        return cls(
            cell_id=_sanitize_cell_id(raw.get("id") or _new_cell_id()),
            cell_type=ctype,
            language=lang,
            source=source,
            outputs=outputs,
            execution_count=ec,
            metadata=meta,
        )


def _format_cell_outputs_as_markdown(outputs: List[Dict[str, Any]]) -> str:
    """Render captured cell outputs into clean Markdown fragments for manuscript export."""
    parts: List[str] = []
    for out in outputs:
        otype = out.get("output_type", "")
        if otype == "stream":
            txt = _from_nb_lines(out.get("text", "")).rstrip("\n")
            if txt:
                parts.append(f"```text\n{txt}\n```")
        elif otype in ("execute_result", "display_data"):
            data = out.get("data") or {}
            if isinstance(data, dict):
                if "image/svg+xml" in data and str(data["image/svg+xml"]).strip():
                    parts.append(str(data["image/svg+xml"]).strip())
                elif "image/png" in data and str(data["image/png"]).strip():
                    b64 = str(data["image/png"]).strip().replace("\n", "")
                    parts.append(f"![Notebook Figure](data:image/png;base64,{b64})")
                elif "application/json" in data and isinstance(data["application/json"], dict):
                    jdata = data["application/json"]
                    cols = jdata.get("columns")
                    rows = jdata.get("rows")
                    if isinstance(cols, list) and cols and isinstance(rows, list):
                        header = "| " + " | ".join(str(c) for c in cols) + " |"
                        sep = "| " + " | ".join("---" for _ in cols) + " |"
                        body_lines = []
                        for r in rows[:50]:
                            if isinstance(r, dict):
                                vals = [str(r.get(c, "")) for c in cols]
                            elif isinstance(r, (list, tuple)):
                                vals = [str(v) for v in r]
                            else:
                                vals = [str(r)]
                            escaped = [v.replace("|", "\\|").replace("\n", " ") for v in vals]
                            body_lines.append("| " + " | ".join(escaped) + " |")
                        parts.append("\n".join([header, sep] + body_lines))
                    elif "text/plain" in data:
                        plain = _from_nb_lines(data["text/plain"]).rstrip("\n")
                        if plain:
                            parts.append(f"```text\n{plain}\n```")
                elif "text/plain" in data:
                    plain = _from_nb_lines(data["text/plain"]).rstrip("\n")
                    if plain:
                        parts.append(f"```text\n{plain}\n```")
        elif otype == "error":
            ename = out.get("ename", "Error")
            evalue = out.get("evalue", "")
            parts.append(f"```text\n{ename}: {evalue}\n```")
    return "\n\n".join(parts)


@dataclass
class NotebookDocument:
    """In-memory representation of a Jupyter nbformat 4.5 notebook document."""

    cells: List[NotebookCell] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=_default_notebook_metadata)
    nbformat: int = 4
    nbformat_minor: int = 5

    def __post_init__(self) -> None:
        if not isinstance(self.cells, list):
            self.cells = list(self.cells or [])
        if not isinstance(self.metadata, dict):
            self.metadata = _default_notebook_metadata()
        self.nbformat = int(self.nbformat or 4)
        self.nbformat_minor = int(self.nbformat_minor if self.nbformat_minor is not None else 5)

    def to_nbformat_dict(self) -> Dict[str, Any]:
        """Serialize entire notebook to JupyterLab / VS Code / Quarto nbformat 4.5 JSON dict."""
        merged_meta = _default_notebook_metadata()
        for k, v in self.metadata.items():
            merged_meta[k] = v
        seen_ids = set()
        serialized_cells: List[Dict[str, Any]] = []
        for cell in self.cells:
            cdict = cell.to_nbformat_dict()
            cid = cdict["id"]
            while cid in seen_ids:
                cid = _new_cell_id()
            seen_ids.add(cid)
            cdict["id"] = cid
            serialized_cells.append(cdict)
        return {
            "cells": serialized_cells,
            "metadata": merged_meta,
            "nbformat": 4,
            "nbformat_minor": 5,
        }

    @classmethod
    def load_ipynb(cls, path: str) -> "NotebookDocument":
        """Load a Jupyter ``.ipynb`` JSON file into a ``NotebookDocument``."""
        abs_path = os.path.abspath(str(path))
        with open(abs_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            raise ValueError(f"Invalid .ipynb root JSON object in {abs_path}")

        meta = dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), dict) else {}
        ks = meta.get("kernelspec") if isinstance(meta.get("kernelspec"), dict) else {}
        ks_lang = str(ks.get("language", "python")).strip().lower()
        default_lang = _EXEC_LANG_ALIASES.get(ks_lang, "python")

        raw_cells = raw.get("cells")
        if raw_cells is None:
            raw_cells = []
        if not isinstance(raw_cells, list):
            raise ValueError(f"Invalid .ipynb 'cells' array in {abs_path}")

        cells: List[NotebookCell] = []
        for item in raw_cells:
            if isinstance(item, dict):
                cells.append(NotebookCell.from_nbformat_dict(item, default_language=default_lang))

        nbformat = int(raw.get("nbformat", 4))
        nbformat_minor = int(raw.get("nbformat_minor", 5))
        return cls(
            cells=cells,
            metadata=meta if meta else _default_notebook_metadata(),
            nbformat=nbformat,
            nbformat_minor=nbformat_minor,
        )

    def save_ipynb(self, path: str) -> str:
        """Atomically save this notebook as valid Jupyter nbformat 4.5 JSON and return its path."""
        abs_path = os.path.abspath(str(path))
        payload = self.to_nbformat_dict()
        serialized = json.dumps(payload, indent=1, ensure_ascii=False) + "\n"
        atomic_write(abs_path, serialized, encoding="utf-8")
        return abs_path

    @classmethod
    def from_markdown(cls, md_text: str) -> "NotebookDocument":
        """Parse Markdown / Quarto text with fenced python/r/sql blocks into notebook cells."""
        text = str(md_text or "").replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            return cls(cells=[])

        lines = text.split("\n")
        cells: List[NotebookCell] = []
        md_buf: List[str] = []
        i = 0
        n = len(lines)

        def _flush_markdown() -> None:
            joined = "\n".join(md_buf).strip()
            md_buf.clear()
            if joined:
                cells.append(
                    NotebookCell(
                        cell_id=_new_cell_id(),
                        cell_type="markdown",
                        language="python",
                        source=joined,
                    )
                )

        while i < n:
            line = lines[i]
            m = _FENCE_OPEN_RE.match(line)
            if m:
                fence = m.group("fence")
                fence_char = fence[0]
                fence_len = len(fence)
                info = m.group("info")
                exec_lang = _parse_executable_fence_language(info)

                # Collect lines up to the matching closing fence
                block_lines: List[str] = []
                j = i + 1
                closed = False
                while j < n:
                    cand = lines[j].strip()
                    if (
                        len(cand) >= fence_len
                        and set(cand) == {fence_char}
                    ):
                        closed = True
                        break
                    block_lines.append(lines[j])
                    j += 1

                if exec_lang is not None:
                    _flush_markdown()
                    cells.append(
                        NotebookCell(
                            cell_id=_new_cell_id(),
                            cell_type="code",
                            language=exec_lang,
                            source="\n".join(block_lines),
                        )
                    )
                else:
                    # Preserve non-executable fences (e.g. mermaid, json, latex) inside Markdown
                    md_buf.append(line)
                    md_buf.extend(block_lines)
                    if closed:
                        md_buf.append(lines[j])

                i = (j + 1) if closed else n
            else:
                md_buf.append(line)
                i += 1

        _flush_markdown()
        return cls(cells=cells)

    def to_markdown(self, include_outputs: bool = False) -> str:
        """Export notebook cells back to clean Markdown / Quarto fenced-chunk format."""
        blocks: List[str] = []
        for cell in self.cells:
            src = cell.source.strip("\n")
            if cell.cell_type == "markdown":
                if src.strip():
                    blocks.append(src)
            elif cell.cell_type == "raw":
                if src.strip():
                    blocks.append(src)
            else:
                lang = cell.language if cell.language in _VALID_LANGUAGES else "python"
                fence = "````" if "```" in src else "```"
                blocks.append(f"{fence}{lang}\n{src}\n{fence}")
                if include_outputs and cell.outputs:
                    out_md = _format_cell_outputs_as_markdown(cell.outputs)
                    if out_md:
                        blocks.append(out_md)
        return "\n\n".join(blocks)


# ---------------------------------------------------------------------------
# Isolated Local Python Kernel Worker Loop (executed strictly in child process)
# ---------------------------------------------------------------------------
_PYTHON_WORKER_SCRIPT = r'''
import ast
import base64
import html as _html
import io
import json
import os
import pathlib
import re
import shlex
import sqlite3
import sys
import time
import traceback
import types

_PROTO_PREFIX = "__MW_NB_RESP__:"
_PROTO_OUT = sys.stdout
_PROTO_IN = sys.stdin

_NAMESPACE = {"__name__": "__main__", "__builtins__": __builtins__}
_EXEC_COUNT = 0
_MEM_SQL_CONN = None
_WIDGET_SPECS = {}
_WIDGET_VALUES = {}
_CURRENT_WIDGETS_USED = set()


def _mw_slider(name, min_val=0, max_val=100, value=0, step=1):
    wname = str(name)
    _CURRENT_WIDGETS_USED.add(wname)
    lo = float(min_val)
    hi = float(max_val)
    if hi < lo:
        lo, hi = hi, lo
    st = abs(float(step)) if step else 1.0
    is_int = isinstance(min_val, int) and isinstance(max_val, int) and isinstance(value, int) and isinstance(step, int)
    raw_val = _WIDGET_VALUES.get(wname, value)
    try:
        num_val = float(raw_val)
    except (TypeError, ValueError):
        num_val = float(value)
    num_val = max(lo, min(hi, num_val))
    final_val = int(round(num_val)) if is_int else num_val
    _WIDGET_VALUES[wname] = final_val
    _WIDGET_SPECS[wname] = {
        "kind": "slider",
        "name": wname,
        "min_val": int(lo) if is_int else lo,
        "max_val": int(hi) if is_int else hi,
        "value": final_val,
        "step": int(st) if is_int else st,
    }
    return final_val


def _mw_dropdown(name, options, value=None):
    wname = str(name)
    _CURRENT_WIDGETS_USED.add(wname)
    opts = list(options) if options is not None else []
    default_v = value if value is not None else (opts[0] if opts else "")
    cur_v = _WIDGET_VALUES.get(wname, default_v)
    if opts and cur_v not in opts:
        cur_v = default_v if default_v in opts else opts[0]
    _WIDGET_VALUES[wname] = cur_v
    _WIDGET_SPECS[wname] = {
        "kind": "dropdown",
        "name": wname,
        "options": opts,
        "value": cur_v,
    }
    return cur_v


def _mw_checkbox(name, value=False):
    wname = str(name)
    _CURRENT_WIDGETS_USED.add(wname)
    cur_v = bool(_WIDGET_VALUES.get(wname, value))
    _WIDGET_VALUES[wname] = cur_v
    _WIDGET_SPECS[wname] = {
        "kind": "checkbox",
        "name": wname,
        "value": cur_v,
    }
    return cur_v


_NAMESPACE["mw_slider"] = _mw_slider
_NAMESPACE["mw_dropdown"] = _mw_dropdown
_NAMESPACE["mw_checkbox"] = _mw_checkbox
_SVG_BLOCK_RE = re.compile(r"<svg\b[^>]*>[\s\S]*?</svg>", re.IGNORECASE)
_MAX_PLAIN_CHARS = 50000
_MAX_HTML_ROWS = 200
_MAX_SQL_ROWS = 1000


def _emit(payload):
    line = _PROTO_PREFIX + json.dumps(payload, ensure_ascii=False, default=str) + "\n"
    _PROTO_OUT.write(line)
    _PROTO_OUT.flush()


def _truncate(text, limit=120):
    s = str(text)
    if len(s) <= limit:
        return s
    return s[: limit - 3] + "..."


def _describe_size(obj):
    shape = getattr(obj, "shape", None)
    if isinstance(shape, tuple):
        if len(shape) == 2:
            return f"{shape[0]} rows x {shape[1]} cols"
        return f"shape={shape}"
    if isinstance(obj, (str,)):
        return f"{len(obj)} chars"
    if isinstance(obj, (bytes, bytearray)):
        return f"{len(obj)} bytes"
    if isinstance(obj, (list, tuple, set, frozenset, dict)):
        return f"{len(obj)} items"
    if isinstance(obj, (types.FunctionType, types.BuiltinFunctionType)):
        return "callable"
    try:
        return f"{sys.getsizeof(obj)} B"
    except Exception:
        return "-"


def _collect_variables():
    items = []
    for name in sorted(_NAMESPACE.keys()):
        if name.startswith("_") or name in ("mw_slider", "mw_dropdown", "mw_checkbox"):
            continue
        obj = _NAMESPACE[name]
        if isinstance(obj, types.ModuleType):
            continue
        tname = type(obj).__name__
        size_str = _describe_size(obj)
        try:
            preview = _truncate(repr(obj), 120)
        except Exception as exc:
            preview = f"<unprintable {tname}: {exc}>"
        items.append({
            "name": name,
            "type": tname,
            "size": size_str,
            "preview": preview,
        })
    return items


def _render_html_table(columns, rows, caption="", truncated=False):
    th = "".join(f"<th>{_html.escape(str(c))}</th>" for c in columns)
    tr_list = []
    for row in rows[:_MAX_HTML_ROWS]:
        tds = "".join(
            f"<td>{_html.escape('' if v is None else str(v))}</td>" for v in row
        )
        tr_list.append(f"<tr>{tds}</tr>")
    cap_html = ""
    if caption:
        suffix = " (truncated)" if truncated else ""
        cap_html = f"<caption>{_html.escape(caption + suffix)}</caption>"
    return (
        "<table class='mw-nb-table'>"
        f"{cap_html}"
        f"<thead><tr>{th}</tr></thead>"
        f"<tbody>{''.join(tr_list)}</tbody>"
        "</table>"
    )


def _format_plain_table(columns, rows, max_rows=50):
    if not columns:
        return "(0 columns)"
    shown = rows[:max_rows]
    str_cols = [str(c) for c in columns]
    str_rows = [["" if v is None else str(v) for v in r] for r in shown]
    widths = [len(c) for c in str_cols]
    for r in str_rows:
        for idx, val in enumerate(r[: len(widths)]):
            if len(val) > widths[idx]:
                widths[idx] = min(len(val), 40)
    header = " | ".join(c.ljust(widths[i]) for i, c in enumerate(str_cols))
    sep = "-+-".join("-" * widths[i] for i in range(len(str_cols)))
    lines = [header, sep]
    for r in str_rows:
        padded = [
            _truncate(r[i] if i < len(r) else "", 40).ljust(widths[i])
            for i in range(len(str_cols))
        ]
        lines.append(" | ".join(padded))
    if len(rows) > max_rows:
        lines.append(f"... ({len(rows)} rows total)")
    return "\n".join(lines)


def _rich_repr_data(val):
    data = {}
    try:
        plain = repr(val)
    except Exception as exc:
        plain = f"<repr error: {exc}>"
    if len(plain) > _MAX_PLAIN_CHARS:
        plain = plain[:_MAX_PLAIN_CHARS] + "\n... [truncated]"
    data["text/plain"] = plain

    repr_svg = getattr(val, "_repr_svg_", None)
    if callable(repr_svg):
        try:
            svg_val = repr_svg()
            if isinstance(svg_val, str) and "<svg" in svg_val.lower():
                data["image/svg+xml"] = svg_val
        except Exception:
            pass

    repr_html = getattr(val, "_repr_html_", None)
    if callable(repr_html):
        try:
            html_val = repr_html()
            if isinstance(html_val, str) and html_val.strip():
                data["text/html"] = html_val
        except Exception:
            pass

    repr_png = getattr(val, "_repr_png_", None)
    if callable(repr_png):
        try:
            png_val = repr_png()
            if isinstance(png_val, (bytes, bytearray)) and png_val:
                data["image/png"] = base64.b64encode(bytes(png_val)).decode("ascii")
            elif isinstance(png_val, str) and png_val.strip():
                data["image/png"] = png_val.strip()
        except Exception:
            pass

    if isinstance(val, str):
        m = _SVG_BLOCK_RE.search(val)
        if m and "image/svg+xml" not in data:
            data["image/svg+xml"] = m.group(0)

    if "text/html" not in data:
        if isinstance(val, dict) and val:
            rows = [[k, v] for k, v in list(val.items())[:_MAX_HTML_ROWS]]
            data["text/html"] = _render_html_table(
                ["Key", "Value"],
                rows,
                caption=f"dict ({len(val)} entries)",
                truncated=len(val) > _MAX_HTML_ROWS,
            )
        elif isinstance(val, list) and val:
            if all(isinstance(x, dict) for x in val[:20]):
                cols = []
                for rec in val[:_MAX_HTML_ROWS]:
                    if isinstance(rec, dict):
                        for k in rec.keys():
                            if k not in cols:
                                cols.append(k)
                rows = [
                    [rec.get(c, "") if isinstance(rec, dict) else "" for c in cols]
                    for rec in val[:_MAX_HTML_ROWS]
                ]
                data["text/html"] = _render_html_table(
                    cols,
                    rows,
                    caption=f"list[dict] ({len(val)} rows)",
                    truncated=len(val) > _MAX_HTML_ROWS,
                )
            elif all(isinstance(x, (list, tuple)) for x in val[:20]):
                max_c = max((len(x) for x in val[:_MAX_HTML_ROWS] if isinstance(x, (list, tuple))), default=0)
                cols = [f"Col {i}" for i in range(max_c)]
                rows = [
                    list(x) + [""] * (max_c - len(x)) if isinstance(x, (list, tuple)) else [x]
                    for x in val[:_MAX_HTML_ROWS]
                ]
                data["text/html"] = _render_html_table(
                    cols,
                    rows,
                    caption=f"table ({len(val)} rows)",
                    truncated=len(val) > _MAX_HTML_ROWS,
                )
            else:
                rows = [[i, v] for i, v in enumerate(val[:_MAX_HTML_ROWS])]
                data["text/html"] = _render_html_table(
                    ["Index", "Value"],
                    rows,
                    caption=f"list ({len(val)} items)",
                    truncated=len(val) > _MAX_HTML_ROWS,
                )
    return data


def _flush_matplotlib_figures():
    outputs = []
    plt = sys.modules.get("matplotlib.pyplot")
    if plt is None:
        return outputs
    try:
        fig_nums = list(plt.get_fignums())
    except Exception:
        return outputs
    for num in fig_nums:
        try:
            fig = plt.figure(num)
            data = {}
            svg_buf = io.StringIO()
            fig.savefig(svg_buf, format="svg", bbox_inches="tight")
            svg_str = svg_buf.getvalue()
            if "<svg" in svg_str.lower():
                data["image/svg+xml"] = svg_str
            png_buf = io.BytesIO()
            fig.savefig(png_buf, format="png", dpi=150, bbox_inches="tight")
            png_bytes = png_buf.getvalue()
            if png_bytes:
                data["image/png"] = base64.b64encode(png_bytes).decode("ascii")
            w, h = fig.get_size_inches()
            data["text/plain"] = f"<Figure {num}: {w:.1f}x{h:.1f} in ({len(fig.axes)} axes)>"
            outputs.append({
                "output_type": "display_data",
                "data": data,
                "metadata": {},
            })
            plt.close(fig)
        except Exception as exc:
            outputs.append({
                "output_type": "stream",
                "name": "stderr",
                "text": f"[Matplotlib capture warning] {exc}\n",
            })
    return outputs


def _split_sql_statements(sql_text):
    stmts = []
    buf = []
    for line in sql_text.splitlines():
        buf.append(line)
        candidate = "\n".join(buf)
        if sqlite3.complete_statement(candidate):
            if candidate.strip():
                stmts.append(candidate.strip())
            buf = []
    tail = "\n".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def _execute_sql_magic(code, timeout_sec):
    global _MEM_SQL_CONN
    lines = code.splitlines()
    first_idx = 0
    while first_idx < len(lines) and not lines[first_idx].strip():
        first_idx += 1
    header = lines[first_idx].strip()
    sql_body = "\n".join(lines[first_idx + 1 :]).strip()

    try:
        tokens = shlex.split(header)
    except ValueError:
        tokens = header.split()
    db_arg = tokens[1] if len(tokens) > 1 else ""

    if not sql_body:
        return True, [], None

    is_ro = False
    db_label = ":memory:"
    close_after = False
    if db_arg and db_arg != ":memory:":
        abs_db = os.path.abspath(os.path.expanduser(db_arg))
        if not os.path.isfile(abs_db):
            err_msg = f"SQLite database file not found: {abs_db}"
            return False, [{
                "output_type": "error",
                "ename": "FileNotFoundError",
                "evalue": err_msg,
                "traceback": [f"FileNotFoundError: {err_msg}"],
            }], err_msg
        uri = pathlib.Path(abs_db).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.execute("PRAGMA query_only = ON")
        is_ro = True
        db_label = os.path.basename(abs_db)
        close_after = True
    else:
        if _MEM_SQL_CONN is None:
            _MEM_SQL_CONN = sqlite3.connect(":memory:")
        conn = _MEM_SQL_CONN

    deadline = time.monotonic() + max(0.5, float(timeout_sec))

    def _progress():
        return 1 if time.monotonic() > deadline else 0

    conn.set_progress_handler(_progress, 10000)
    try:
        statements = _split_sql_statements(sql_body)
        last_cols = None
        last_rows = []
        truncated = False
        affected = 0
        for stmt in statements:
            cur = conn.execute(stmt)
            if cur.description is not None:
                last_cols = [d[0] for d in cur.description]
                fetched = cur.fetchmany(_MAX_SQL_ROWS + 1)
                if len(fetched) > _MAX_SQL_ROWS:
                    truncated = True
                    fetched = fetched[:_MAX_SQL_ROWS]
                last_rows = [list(r) for r in fetched]
            else:
                if cur.rowcount is not None and cur.rowcount >= 0:
                    affected += cur.rowcount
        if not is_ro:
            conn.commit()

        outputs = []
        if last_cols is not None:
            row_dicts = [dict(zip(last_cols, r)) for r in last_rows]
            _NAMESPACE["sql_result"] = row_dicts
            html_tbl = _render_html_table(
                last_cols,
                last_rows,
                caption=f"SQLite ({db_label}, {'read-only' if is_ro else 'memory'}) — {len(last_rows)} row(s)",
                truncated=truncated,
            )
            plain_tbl = _format_plain_table(last_cols, last_rows)
            outputs.append({
                "output_type": "execute_result",
                "execution_count": _EXEC_COUNT,
                "data": {
                    "text/html": html_tbl,
                    "application/json": {
                        "columns": last_cols,
                        "rows": row_dicts,
                        "row_count": len(last_rows),
                        "truncated": truncated,
                        "read_only": is_ro,
                        "database": db_label,
                    },
                    "text/plain": plain_tbl,
                },
                "metadata": {},
            })
        else:
            msg = f"SQL executed successfully ({affected} row(s) affected).\n"
            outputs.append({
                "output_type": "stream",
                "name": "stdout",
                "text": msg,
            })
        return True, outputs, None
    except Exception as exc:
        tb = traceback.format_exception(type(exc), exc, exc.__traceback__)
        err_out = {
            "output_type": "error",
            "ename": type(exc).__name__,
            "evalue": str(exc),
            "traceback": tb,
        }
        return False, [err_out], f"{type(exc).__name__}: {exc}"
    finally:
        try:
            conn.set_progress_handler(None, 0)
        except Exception:
            pass
        if close_after:
            try:
                conn.close()
            except Exception:
                pass


def _execute_python_cell(code, timeout_sec):
    global _EXEC_COUNT
    _EXEC_COUNT += 1
    _CURRENT_WIDGETS_USED.clear()
    t0 = time.monotonic()

    stripped = code.lstrip()
    if stripped.lower().startswith("%%sql"):
        ok, outputs, err = _execute_sql_magic(code, timeout_sec)
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        return {
            "ok": ok,
            "execution_count": _EXEC_COUNT,
            "outputs": outputs,
            "variables": _collect_variables(),
            "widgets": dict(_WIDGET_SPECS),
            "widgets_used": sorted(_CURRENT_WIDGETS_USED),
            "error": err,
            "elapsed_ms": elapsed_ms,
        }

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    outputs = []
    ok = True
    err_str = None
    result_val = None
    has_result = False

    old_stdout, old_stderr = sys.stdout, sys.stderr
    sys.stdout = stdout_buf
    sys.stderr = stderr_buf
    try:
        filename = f"<cell-{_EXEC_COUNT}>"
        tree = ast.parse(code, filename=filename, mode="exec")
        suppress_last = code.rstrip().endswith(";")
        if tree.body and isinstance(tree.body[-1], ast.Expr) and not suppress_last:
            last_expr = tree.body.pop()
            if tree.body:
                exec_code = compile(tree, filename, "exec")
                exec(exec_code, _NAMESPACE)
            eval_tree = ast.Expression(body=last_expr.value)
            ast.fix_missing_locations(eval_tree)
            eval_code = compile(eval_tree, filename, "eval")
            result_val = eval(eval_code, _NAMESPACE)
            has_result = True
        else:
            exec_code = compile(tree, filename, "exec")
            exec(exec_code, _NAMESPACE)
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            raise
        ok = False
        tb_lines = traceback.format_exception(type(exc), exc, exc.__traceback__)
        err_str = f"{type(exc).__name__}: {exc}"
        outputs.append({
            "output_type": "error",
            "ename": type(exc).__name__,
            "evalue": str(exc),
            "traceback": tb_lines,
        })
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr

    out_text = stdout_buf.getvalue()
    err_text = stderr_buf.getvalue()

    final_outputs = []
    if out_text:
        final_outputs.append({
            "output_type": "stream",
            "name": "stdout",
            "text": out_text,
        })
        svg_match = _SVG_BLOCK_RE.search(out_text)
        if svg_match:
            final_outputs.append({
                "output_type": "display_data",
                "data": {
                    "image/svg+xml": svg_match.group(0),
                    "text/plain": "<Inline SVG output>",
                },
                "metadata": {},
            })
    if err_text:
        final_outputs.append({
            "output_type": "stream",
            "name": "stderr",
            "text": err_text,
        })
    if has_result and result_val is not None:
        final_outputs.append({
            "output_type": "execute_result",
            "execution_count": _EXEC_COUNT,
            "data": _rich_repr_data(result_val),
            "metadata": {},
        })

    final_outputs.extend(_flush_matplotlib_figures())
    final_outputs.extend(outputs)

    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    return {
        "ok": ok,
        "execution_count": _EXEC_COUNT,
        "outputs": final_outputs,
        "variables": _collect_variables(),
        "widgets": dict(_WIDGET_SPECS),
        "widgets_used": sorted(_CURRENT_WIDGETS_USED),
        "error": err_str,
        "elapsed_ms": elapsed_ms,
    }


def _main():
    _emit({"ready": True, "pid": os.getpid()})
    for raw_line in _PROTO_IN:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as exc:
            _emit({"ok": False, "error": f"Protocol JSON error: {exc}"})
            continue
        cmd = req.get("cmd", "")
        if cmd == "shutdown":
            _emit({"ok": True, "shutdown": True})
            break
        elif cmd == "get_variables":
            _emit({"ok": True, "variables": _collect_variables()})
        elif cmd == "get_widgets":
            _emit({"ok": True, "widgets": dict(_WIDGET_SPECS)})
        elif cmd == "set_widget":
            wname = str(req.get("name", ""))
            wval = req.get("value")
            if wname:
                spec = _WIDGET_SPECS.get(wname)
                if spec is not None and spec.get("kind") == "checkbox":
                    wval = bool(wval)
                elif spec is not None and spec.get("kind") == "slider":
                    try:
                        lo = float(spec.get("min_val", wval))
                        hi = float(spec.get("max_val", wval))
                        clamped = max(lo, min(hi, float(wval)))
                        wval = int(round(clamped)) if isinstance(spec.get("min_val"), int) and isinstance(spec.get("max_val"), int) and isinstance(spec.get("step"), int) else clamped
                    except (TypeError, ValueError):
                        pass
                _WIDGET_VALUES[wname] = wval
                if spec is not None:
                    spec["value"] = wval
            _emit({"ok": True, "widgets": dict(_WIDGET_SPECS)})
        elif cmd == "execute":
            res = _execute_python_cell(
                str(req.get("code", "")),
                float(req.get("timeout_sec", 30.0)),
            )
            _emit(res)
        else:
            _emit({"ok": False, "error": f"Unknown kernel command: {cmd}"})


if __name__ == "__main__":
    _main()
'''


class PersistentPythonKernel:
    """
    Persistent local Python kernel running inside a dedicated child subprocess
    communicating strictly over newline-delimited JSON stdin/stdout pipes.
    """

    def __init__(self, python_executable: Optional[str] = None) -> None:
        self._python_exe: str = str(python_executable or sys.executable)
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._resp_queue: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()
        self._temp_dir: Optional[str] = None
        self._execution_count: int = 0
        self._last_variables: List[Dict[str, str]] = []
        self._widgets: Dict[str, Dict[str, Any]] = {}
        self._cell_sources: Dict[str, str] = {}
        self._cell_widget_deps: Dict[str, Set[str]] = {}
        self._cell_order: List[str] = []
        self._worker_pid: Optional[int] = None
        _ACTIVE_PY_KERNELS.add(self)

    @property
    def python_executable(self) -> str:
        """Return currently configured Python interpreter executable path."""
        return self._python_exe

    def set_python_executable(self, executable: str) -> None:
        """Switch the Python executable used by this kernel (stops any live worker cleanly)."""
        exe_clean = str(executable or "").strip()
        if not exe_clean:
            raise ValueError("Python executable path must be non-empty.")
        with self._lock:
            if os.path.abspath(exe_clean) != os.path.abspath(self._python_exe):
                self.stop()
                self._python_exe = exe_clean

    @property
    def worker_pid(self) -> Optional[int]:
        """Return OS PID of the currently running child worker process, or None."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return self._proc.pid
            return None

    def is_alive(self) -> bool:
        """Return True if the dedicated local Python worker subprocess is running."""
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def _reader_loop(
        self,
        stream: Any,
        target_queue: "queue.Queue[Optional[Dict[str, Any]]]",
    ) -> None:
        try:
            for raw_line in stream:
                if raw_line.startswith(_PROTO_PREFIX):
                    payload_text = raw_line[len(_PROTO_PREFIX) :].strip()
                    try:
                        parsed = json.loads(payload_text)
                        if isinstance(parsed, dict):
                            target_queue.put(parsed)
                    except json.JSONDecodeError as exc:
                        log_suppressed(_logger, "Malformed JSON line from Python kernel", exc)
        except (OSError, ValueError) as exc:
            log_suppressed(_logger, "Python kernel stdout reader exited", exc)
        finally:
            target_queue.put(None)

    def start(self) -> None:
        """Spawn the persistent Python worker subprocess if not already alive."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            self._cleanup_process_resources()
            self._temp_dir = tempfile.mkdtemp(prefix="mw_py_kernel_")
            mpl_dir = os.path.join(self._temp_dir, "mplconfig")
            os.makedirs(mpl_dir, exist_ok=True)

            env = dict(os.environ)
            env["MPLBACKEND"] = "Agg"
            env["MPLCONFIGDIR"] = mpl_dir
            env["PYTHONUNBUFFERED"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            env.setdefault("QT_QPA_PLATFORM", "offscreen")

            self._resp_queue = queue.Queue()
            self._proc = subprocess.Popen(
                [self._python_exe, "-u", "-c", _PYTHON_WORKER_SCRIPT],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
            )
            self._worker_pid = self._proc.pid
            self._reader_thread = threading.Thread(
                target=self._reader_loop,
                args=(self._proc.stdout, self._resp_queue),
                name=f"mw-py-kernel-reader-{self._proc.pid}",
                daemon=True,
            )
            self._reader_thread.start()

            try:
                ready = self._resp_queue.get(timeout=15.0)
            except queue.Empty as exc:
                self.stop()
                raise RuntimeError("PersistentPythonKernel failed startup handshake (timeout)") from exc

            if not isinstance(ready, dict) or not ready.get("ready"):
                stderr_hint = self._drain_stderr_best_effort()
                self.stop()
                raise RuntimeError(
                    f"PersistentPythonKernel exited prematurely during startup: {stderr_hint}"
                )

    def _drain_stderr_best_effort(self) -> str:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return ""
        try:
            if proc.poll() is not None:
                return proc.stderr.read().strip()
        except (OSError, ValueError) as exc:
            log_suppressed(_logger, "Failed reading kernel stderr", exc)
        return ""

    def _cleanup_process_resources(self) -> None:
        proc = self._proc
        self._proc = None
        self._worker_pid = None
        if proc is not None:
            if proc.poll() is None:
                try:
                    if proc.stdin is not None and not proc.stdin.closed:
                        proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                        proc.stdin.flush()
                except (OSError, ValueError, BrokenPipeError) as exc:
                    log_suppressed(_logger, "Best-effort kernel shutdown send failed", exc)
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired as exc:
                    log_suppressed(_logger, "Kernel graceful shutdown timed out; terminating", exc)
                    try:
                        proc.terminate()
                        proc.wait(timeout=1.0)
                    except (OSError, subprocess.TimeoutExpired) as exc2:
                        log_suppressed(_logger, "Kernel terminate timed out; killing", exc2)
                        try:
                            proc.kill()
                            proc.wait(timeout=2.0)
                        except (OSError, subprocess.TimeoutExpired) as exc3:
                            log_suppressed(_logger, "Kernel kill/wait warning", exc3)

            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except (OSError, ValueError) as exc:
                        log_suppressed(_logger, "Closing kernel pipe failed", exc)

        reader = self._reader_thread
        self._reader_thread = None
        if reader is not None and reader.is_alive() and reader is not threading.current_thread():
            try:
                reader.join(timeout=0.5)
            except RuntimeError as exc:
                log_suppressed(_logger, "Kernel reader join warning", exc)

        tmp_dir = self._temp_dir
        self._temp_dir = None
        if tmp_dir and os.path.isdir(tmp_dir):
            try:
                shutil.rmtree(tmp_dir)
            except OSError as exc:
                log_suppressed(_logger, f"Removing kernel temp dir {tmp_dir} failed", exc)

    def stop(self) -> None:
        """Stop the persistent Python worker process cleanly and free all OS resources."""
        with self._lock:
            self._cleanup_process_resources()
            self._last_variables = []
            self._widgets = {}
            self._cell_widget_deps = {}

    def restart(self) -> None:
        """Terminate any existing worker and start a fresh empty Python kernel session."""
        with self._lock:
            self.stop()
            self._execution_count = 0
            self.start()

    def _send_and_wait(
        self,
        payload: Dict[str, Any],
        timeout_sec: float,
    ) -> Tuple[Optional[Dict[str, Any]], bool]:
        """Send JSON request to worker and wait up to timeout_sec. Returns (response, timed_out)."""
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            return None, False
        wire = json.dumps(payload, ensure_ascii=False) + "\n"
        try:
            proc.stdin.write(wire)
            proc.stdin.flush()
        except (OSError, ValueError, BrokenPipeError) as exc:
            log_suppressed(_logger, "Failed writing command to Python kernel stdin", exc)
            return None, False

        try:
            resp = self._resp_queue.get(timeout=max(0.05, float(timeout_sec)))
            return resp, False
        except queue.Empty:
            return None, True

    def execute(self, code: str, timeout_sec: float = 30.0) -> Dict[str, Any]:
        """Execute a Python or ``%%sql`` cell in the persistent kernel with timeout guard."""
        t0 = time.monotonic()
        with self._lock:
            if not self.is_alive():
                self.start()
            self._execution_count += 1
            expected_count = self._execution_count

            resp, timed_out = self._send_and_wait(
                {
                    "cmd": "execute",
                    "code": str(code or ""),
                    "timeout_sec": float(timeout_sec),
                },
                timeout_sec=float(timeout_sec),
            )
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)

            if timed_out:
                self.stop()
                msg = (
                    f"TimeoutError: Cell execution exceeded {float(timeout_sec):.2f}s "
                    "(kernel stopped; call restart() or run another cell to start a fresh kernel)"
                )
                return {
                    "ok": False,
                    "execution_count": expected_count,
                    "outputs": [
                        {
                            "output_type": "error",
                            "ename": "TimeoutError",
                            "evalue": msg,
                            "traceback": [msg],
                        }
                    ],
                    "variables": [],
                    "error": msg,
                    "elapsed_ms": elapsed_ms,
                }

            if resp is None:
                stderr_hint = self._drain_stderr_best_effort()
                self.stop()
                err_msg = f"KernelTerminatedError: Python kernel process exited unexpectedly. {stderr_hint}".strip()
                return {
                    "ok": False,
                    "execution_count": expected_count,
                    "outputs": [
                        {
                            "output_type": "error",
                            "ename": "KernelTerminatedError",
                            "evalue": err_msg,
                            "traceback": [err_msg],
                        }
                    ],
                    "variables": [],
                    "error": err_msg,
                    "elapsed_ms": elapsed_ms,
                }

            self._execution_count = int(resp.get("execution_count", expected_count))
            variables = list(resp.get("variables") or [])
            self._last_variables = variables
            widgets_map = resp.get("widgets")
            if isinstance(widgets_map, dict):
                self._widgets = dict(widgets_map)
            widgets_used = list(resp.get("widgets_used") or [])
            return {
                "ok": bool(resp.get("ok", False)),
                "execution_count": self._execution_count,
                "outputs": list(resp.get("outputs") or []),
                "variables": variables,
                "widgets": dict(self._widgets),
                "widgets_used": widgets_used,
                "error": resp.get("error"),
                "elapsed_ms": float(resp.get("elapsed_ms", elapsed_ms)),
            }

    def get_widgets(self) -> Dict[str, Dict[str, Any]]:
        """Return currently registered reactive widget specs and values."""
        with self._lock:
            if self.is_alive():
                resp, timed_out = self._send_and_wait({"cmd": "get_widgets"}, timeout_sec=5.0)
                if not timed_out and isinstance(resp, dict) and isinstance(resp.get("widgets"), dict):
                    self._widgets = dict(resp["widgets"])
            return {k: dict(v) for k, v in self._widgets.items()}

    def set_widget_value(self, name: str, value: Any) -> Dict[str, Any]:
        """Update a reactive widget's value in the persistent Python kernel."""
        wname = str(name or "").strip()
        if not wname:
            raise ValueError("Widget name must be non-empty.")
        with self._lock:
            if not self.is_alive():
                self.start()
            resp, timed_out = self._send_and_wait(
                {"cmd": "set_widget", "name": wname, "value": value},
                timeout_sec=5.0,
            )
            if not timed_out and isinstance(resp, dict) and isinstance(resp.get("widgets"), dict):
                self._widgets = dict(resp["widgets"])
            else:
                spec = self._widgets.setdefault(wname, {"kind": "custom", "name": wname, "value": value})
                spec["value"] = value
            return dict(self._widgets.get(wname, {"name": wname, "value": value}))

    def register_cell_source(self, cell_id: str, code: str) -> None:
        """Record or update a cell's source for reactive widget dependency re-execution."""
        cid = str(cell_id)
        with self._lock:
            if cid not in self._cell_order:
                self._cell_order.append(cid)
            self._cell_sources[cid] = str(code or "")

    def execute_cell(
        self,
        cell_id: str,
        code: str,
        timeout_sec: float = 30.0,
    ) -> Dict[str, Any]:
        """Execute a named cell and track which reactive widgets it depends on."""
        cid = str(cell_id)
        self.register_cell_source(cid, code)
        res = self.execute(code, timeout_sec=timeout_sec)
        with self._lock:
            used = set(res.get("widgets_used") or [])
            # Also detect explicit references to already-registered widget names in cell source
            for wname in self._widgets:
                if re.search(rf"""["']{re.escape(wname)}["']""", str(code or "")):
                    used.add(wname)
            self._cell_widget_deps[cid] = used
        return res

    def get_dependent_cells(self, widget_name: str) -> List[str]:
        """Return ordered cell IDs that depend on `widget_name`."""
        wname = str(widget_name or "").strip()
        with self._lock:
            return [cid for cid in self._cell_order if wname in self._cell_widget_deps.get(cid, set())]

    def update_widget_and_rerun(
        self,
        name: str,
        value: Any,
        *,
        cell_sources: Optional[Dict[str, str]] = None,
        timeout_sec: float = 30.0,
    ) -> List[Dict[str, Any]]:
        """Update reactive widget `name` and automatically re-execute all dependent cells."""
        wname = str(name or "").strip()
        self.set_widget_value(wname, value)
        if cell_sources is not None:
            for cid, src in cell_sources.items():
                self.register_cell_source(cid, src)
        dep_ids = self.get_dependent_cells(wname)
        rerun_results: List[Dict[str, Any]] = []
        for cid in dep_ids:
            src = self._cell_sources.get(cid, "")
            res = self.execute_cell(cid, src, timeout_sec=timeout_sec)
            rerun_results.append({"cell_id": cid, "result": res})
        return rerun_results

    def get_variables(self) -> List[Dict[str, str]]:
        """Query the live worker namespace and return ``[{name, type, size, preview}]``."""
        with self._lock:
            if not self.is_alive():
                return []
            resp, timed_out = self._send_and_wait({"cmd": "get_variables"}, timeout_sec=5.0)
            if timed_out or not isinstance(resp, dict) or not resp.get("ok"):
                return list(self._last_variables)
            variables = list(resp.get("variables") or [])
            self._last_variables = variables
            return variables


# ---------------------------------------------------------------------------
# Persistent Local R Kernel (Rscript + .RData session persistence)
# ---------------------------------------------------------------------------
_R_WRAPPER_TEMPLATE = r'''
local({
  args <- commandArgs(trailingOnly = TRUE)
  cell_file <- args[1]
  rdata_file <- args[2]
  vars_file <- args[3]
  err_file <- args[4]
  plot_dir <- args[5]

  if (file.exists(rdata_file)) {
    tryCatch(load(rdata_file, envir = .GlobalEnv), error = function(e) NULL)
  }

  plot_dev_open <- FALSE
  tryCatch({
    if (isTRUE(capabilities("cairo"))) {
      grDevices::svg(filename = file.path(plot_dir, "plot_%03d.svg"), width = 7, height = 4.5, onefile = FALSE)
      plot_dev_open <- TRUE
    }
  }, error = function(e) {
    plot_dev_open <<- FALSE
  })

  err_msg <- ""
  tryCatch({
    exprs <- parse(file = cell_file)
    for (i in seq_along(exprs)) {
      res <- withVisible(eval(exprs[[i]], envir = .GlobalEnv))
      if (isTRUE(res$visible) && !is.null(res$value)) {
        print(res$value)
      }
    }
  }, error = function(e) {
    err_msg <<- conditionMessage(e)
  })

  if (plot_dev_open) {
    tryCatch(grDevices::dev.off(), error = function(e) NULL)
  }

  if (nzchar(err_msg)) {
    writeLines(err_msg, con = err_file, useBytes = TRUE)
  }

  tryCatch(
    save(list = ls(envir = .GlobalEnv, all.names = TRUE), file = rdata_file, envir = .GlobalEnv),
    error = function(e) NULL
  )

  obj_names <- sort(ls(envir = .GlobalEnv))
  lines <- character(0)
  for (nm in obj_names) {
    val <- get(nm, envir = .GlobalEnv)
    cls <- paste(class(val), collapse = ",")
    sz <- if (is.data.frame(val) || is.matrix(val)) {
      paste0(nrow(val), " rows x ", ncol(val), " cols")
    } else if (is.function(val)) {
      "callable"
    } else {
      paste0(length(val), " items")
    }
    prev <- tryCatch({
      txt <- paste(utils::capture.output(utils::str(val, max.level = 1, vec.len = 4, give.attr = FALSE)), collapse = " ")
      txt <- gsub("[\t\r\n]+", " ", txt)
      if (nchar(txt) > 120) paste0(substr(txt, 1, 117), "...") else txt
    }, error = function(e) paste0("<", cls, ">"))
    lines <- c(lines, paste(nm, cls, sz, prev, sep = "\t"))
  }
  writeLines(lines, con = vars_file, useBytes = TRUE)
})
'''


class PersistentRKernel:
    """
    Offline R kernel backed by ``Rscript`` with persistent ``.RData`` workspace
    in a clean temporary session directory and graceful missing-R fallback.
    """

    def __init__(self, rscript_path: Optional[str] = None) -> None:
        self._explicit_rscript: Optional[str] = rscript_path
        self._lock = threading.RLock()
        self._session_dir: Optional[str] = None
        self._execution_count: int = 0
        self._last_variables: List[Dict[str, str]] = []
        _ACTIVE_R_KERNELS.add(self)

    def _resolve_rscript(self) -> Optional[str]:
        if self._explicit_rscript is not None:
            if os.path.isfile(self._explicit_rscript) and os.access(self._explicit_rscript, os.X_OK):
                return self._explicit_rscript
            return shutil.which(self._explicit_rscript)
        return shutil.which("Rscript")

    def is_available(self) -> bool:
        """Return True when a runnable ``Rscript`` binary is installed on PATH."""
        return self._resolve_rscript() is not None

    def _ensure_session_dir(self) -> str:
        if self._session_dir is None or not os.path.isdir(self._session_dir):
            self._session_dir = tempfile.mkdtemp(prefix="mw_r_kernel_")
            wrapper_path = os.path.join(self._session_dir, "_mw_runner.R")
            with open(wrapper_path, "w", encoding="utf-8") as fh:
                fh.write(_R_WRAPPER_TEMPLATE)
        return self._session_dir

    def execute(self, code: str, timeout_sec: float = 30.0) -> Dict[str, Any]:
        """Execute an R cell, persisting workspace ``.RData`` and returning ``ls()`` variables."""
        t0 = time.monotonic()
        with self._lock:
            rscript = self._resolve_rscript()
            if not rscript:
                elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
                msg = (
                    "Rscript executable not found on PATH. "
                    "Install R (https://cran.r-project.org/) to execute R notebook cells."
                )
                return {
                    "ok": False,
                    "execution_count": self._execution_count,
                    "outputs": [
                        {
                            "output_type": "error",
                            "ename": "RKernelUnavailableError",
                            "evalue": msg,
                            "traceback": [f"RKernelUnavailableError: {msg}"],
                        }
                    ],
                    "variables": list(self._last_variables),
                    "error": msg,
                    "elapsed_ms": elapsed_ms,
                }

            self._execution_count += 1
            exec_num = self._execution_count
            sdir = self._ensure_session_dir()
            wrapper_path = os.path.join(sdir, "_mw_runner.R")
            cell_path = os.path.join(sdir, "_mw_cell.R")
            rdata_path = os.path.join(sdir, "workspace.RData")
            vars_path = os.path.join(sdir, "_mw_vars.tsv")
            err_path = os.path.join(sdir, "_mw_err.txt")
            plot_dir = os.path.join(sdir, f"plots_{exec_num}")
            os.makedirs(plot_dir, exist_ok=True)

            for stale in (vars_path, err_path):
                if os.path.exists(stale):
                    try:
                        os.unlink(stale)
                    except OSError as exc:
                        log_suppressed(_logger, f"Could not remove stale R temp file {stale}", exc)

            with open(cell_path, "w", encoding="utf-8") as fh:
                fh.write(str(code or "") + "\n")

            try:
                proc = subprocess.run(
                    [rscript, "--vanilla", wrapper_path, cell_path, rdata_path, vars_path, err_path, plot_dir],
                    cwd=sdir,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=max(0.5, float(timeout_sec)),
                    check=False,
                )
            except subprocess.TimeoutExpired:
                elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
                msg = f"TimeoutError: R cell execution exceeded {float(timeout_sec):.2f}s"
                return {
                    "ok": False,
                    "execution_count": exec_num,
                    "outputs": [
                        {
                            "output_type": "error",
                            "ename": "TimeoutError",
                            "evalue": msg,
                            "traceback": [msg],
                        }
                    ],
                    "variables": list(self._last_variables),
                    "error": msg,
                    "elapsed_ms": elapsed_ms,
                }
            except OSError as exc:
                elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
                msg = f"Failed to launch Rscript: {exc}"
                return {
                    "ok": False,
                    "execution_count": exec_num,
                    "outputs": [
                        {
                            "output_type": "error",
                            "ename": type(exc).__name__,
                            "evalue": msg,
                            "traceback": [msg],
                        }
                    ],
                    "variables": list(self._last_variables),
                    "error": msg,
                    "elapsed_ms": elapsed_ms,
                }

            outputs: List[Dict[str, Any]] = []
            if proc.stdout:
                outputs.append({"output_type": "stream", "name": "stdout", "text": proc.stdout})
            if proc.stderr:
                outputs.append({"output_type": "stream", "name": "stderr", "text": proc.stderr})

            # Collect any inline SVG plots emitted by this R cell
            try:
                for fname in sorted(os.listdir(plot_dir)):
                    if not fname.lower().endswith(".svg"):
                        continue
                    fpath = os.path.join(plot_dir, fname)
                    if os.path.getsize(fpath) < 20:
                        continue
                    with open(fpath, "r", encoding="utf-8", errors="replace") as pfh:
                        svg_text = pfh.read()
                    if "<svg" in svg_text.lower():
                        outputs.append(
                            {
                                "output_type": "display_data",
                                "data": {
                                    "image/svg+xml": svg_text,
                                    "text/plain": f"<R SVG Figure: {fname}>",
                                },
                                "metadata": {},
                            }
                        )
            except OSError as exc:
                log_suppressed(_logger, "Failed inspecting R plot directory", exc)

            # Parse R environment variables emitted from ls()
            variables: List[Dict[str, str]] = []
            if os.path.isfile(vars_path):
                try:
                    with open(vars_path, "r", encoding="utf-8", errors="replace") as vfh:
                        for raw_ln in vfh:
                            ln = raw_ln.rstrip("\r\n")
                            if not ln:
                                continue
                            parts = ln.split("\t", 3)
                            while len(parts) < 4:
                                parts.append("")
                            variables.append(
                                {
                                    "name": parts[0],
                                    "type": parts[1],
                                    "size": parts[2],
                                    "preview": parts[3],
                                }
                            )
                except OSError as exc:
                    log_suppressed(_logger, "Failed reading R variables manifest", exc)
            self._last_variables = variables

            err_str: Optional[str] = None
            ok = True
            if os.path.isfile(err_path):
                try:
                    with open(err_path, "r", encoding="utf-8", errors="replace") as efh:
                        em = efh.read().strip()
                    if em:
                        ok = False
                        err_str = f"RError: {em}"
                        outputs.append(
                            {
                                "output_type": "error",
                                "ename": "RError",
                                "evalue": em,
                                "traceback": [err_str],
                            }
                        )
                except OSError as exc:
                    log_suppressed(_logger, "Failed reading R error manifest", exc)
            elif proc.returncode != 0:
                ok = False
                err_str = f"RProcessError: Rscript exited with status {proc.returncode}"
                outputs.append(
                    {
                        "output_type": "error",
                        "ename": "RProcessError",
                        "evalue": err_str,
                        "traceback": [err_str],
                    }
                )

            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            return {
                "ok": ok,
                "execution_count": exec_num,
                "outputs": outputs,
                "variables": variables,
                "error": err_str,
                "elapsed_ms": elapsed_ms,
            }

    def get_variables(self) -> List[Dict[str, str]]:
        """Return latest captured R ``ls()`` environment variables."""
        with self._lock:
            return list(self._last_variables)

    def restart(self) -> None:
        """Reset the R session workspace ``.RData`` and execution count."""
        with self._lock:
            self._execution_count = 0
            self._last_variables = []
            if self._session_dir and os.path.isdir(self._session_dir):
                rdata = os.path.join(self._session_dir, "workspace.RData")
                if os.path.exists(rdata):
                    try:
                        os.unlink(rdata)
                    except OSError as exc:
                        log_suppressed(_logger, "Failed removing R workspace.RData on restart", exc)

    def stop(self) -> None:
        """Delete the temporary R session directory and reset state cleanly."""
        with self._lock:
            self._execution_count = 0
            self._last_variables = []
            sdir = self._session_dir
            self._session_dir = None
            if sdir and os.path.isdir(sdir):
                try:
                    shutil.rmtree(sdir)
                except OSError as exc:
                    log_suppressed(_logger, f"Failed removing R session temp dir {sdir}", exc)


def render_outputs_to_html(
    outputs: List[Dict[str, Any]],
    tokens: Optional[Dict[str, str]] = None,
) -> str:
    """Render a list of Jupyter notebook cell outputs into themed standalone HTML."""
    tok = tokens or {
        "editor_bg": "#fdfcf9",
        "surface": "#f9f8f4",
        "surface_alt": "#efede7",
        "border": "#dad6cc",
        "text": "#23262c",
        "text_muted": "#646a76",
        "danger": "#c23b3b",
        "accent": "#2b64a8",
    }
    if not outputs:
        return ""

    css = (
        f"<style>"
        f"body {{ margin: 4px 6px; font-family: -apple-system, 'Segoe UI', sans-serif; "
        f"font-size: 12px; color: {tok['text']}; background: {tok['editor_bg']}; }}"
        f"pre.mw-stdout {{ margin: 4px 0; padding: 6px 8px; background: {tok['surface']}; "
        f"border-left: 3px solid {tok['accent']}; white-space: pre-wrap; "
        f"font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace; font-size: 12px; }}"
        f"pre.mw-stderr {{ margin: 4px 0; padding: 6px 8px; background: {tok['surface_alt']}; "
        f"border-left: 3px solid {tok['danger']}; color: {tok['danger']}; white-space: pre-wrap; "
        f"font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace; font-size: 12px; }}"
        f"pre.mw-error {{ margin: 4px 0; padding: 6px 8px; background: {tok['surface_alt']}; "
        f"border: 1px solid {tok['danger']}; color: {tok['danger']}; white-space: pre-wrap; "
        f"font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace; font-size: 11.5px; }}"
        f"table.mw-nb-table, table {{ border-collapse: collapse; margin: 6px 0; width: 100%; font-size: 11.5px; }}"
        f"table th, table td {{ border: 1px solid {tok['border']}; padding: 4px 7px; text-align: left; }}"
        f"table th {{ background: {tok['surface_alt']}; font-weight: 600; }}"
        f"table caption {{ caption-side: top; text-align: left; color: {tok['text_muted']}; "
        f"font-size: 11px; margin-bottom: 3px; }}"
        f".mw-img-wrap {{ margin: 6px 0; }}"
        f".mw-img-wrap img {{ max-width: 100%; height: auto; border: 1px solid {tok['border']}; }}"
        f"</style>"
    )

    chunks: List[str] = [css]
    for out in outputs:
        otype = str(out.get("output_type", ""))
        if otype == "stream":
            name = str(out.get("name", "stdout"))
            txt = _from_nb_lines(out.get("text", ""))
            cls_name = "mw-stderr" if name == "stderr" else "mw-stdout"
            chunks.append(f"<pre class='{cls_name}'>{html_lib.escape(txt)}</pre>")
        elif otype in ("execute_result", "display_data"):
            data = out.get("data") or {}
            if not isinstance(data, dict):
                continue
            rendered_rich = False
            if "image/png" in data and str(data["image/png"]).strip():
                b64 = str(data["image/png"]).strip().replace("\n", "")
                chunks.append(
                    f"<div class='mw-img-wrap'><img alt='Plot Output' src='data:image/png;base64,{b64}'/></div>"
                )
                rendered_rich = True
            elif "image/svg+xml" in data and str(data["image/svg+xml"]).strip():
                svg_str = str(data["image/svg+xml"]).strip()
                svg_b64 = base64.b64encode(svg_str.encode("utf-8")).decode("ascii")
                chunks.append(
                    f"<div class='mw-img-wrap' data-svg='true'>"
                    f"<img alt='SVG Output' src='data:image/svg+xml;base64,{svg_b64}'/>"
                    f"</div>"
                )
                rendered_rich = True
            if "text/html" in data and str(data["text/html"]).strip():
                chunks.append(f"<div class='mw-html-out'>{data['text/html']}</div>")
                rendered_rich = True
            if not rendered_rich and "text/plain" in data:
                plain = _from_nb_lines(data["text/plain"])
                chunks.append(f"<pre class='mw-stdout'>{html_lib.escape(plain)}</pre>")
        elif otype == "error":
            tb = out.get("traceback") or []
            if isinstance(tb, list) and tb:
                text = "".join(str(line) for line in tb)
            else:
                text = f"{out.get('ename', 'Error')}: {out.get('evalue', '')}"
            chunks.append(f"<pre class='mw-error'>{html_lib.escape(text)}</pre>")
    return "".join(chunks)


# ==============================================================================
# Wave K: Deterministic bdb Step-Through Debugger, Reactive Widgets & Local Envs
# ==============================================================================


class ReactiveWidgetRegistry:
    """In-memory declarative reactive widget registry (`mw_slider`, `mw_dropdown`, `mw_checkbox`)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._widgets: Dict[str, Dict[str, Any]] = {}
        self._listeners: List[Callable[[str, Any], None]] = []

    def add_listener(self, callback: Callable[[str, Any], None]) -> None:
        with self._lock:
            if callable(callback) and callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[str, Any], None]) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def clear(self) -> None:
        with self._lock:
            self._widgets.clear()

    def register_slider(
        self,
        name: str,
        min_val: float,
        max_val: float,
        value: float,
        step: float = 1,
    ) -> Any:
        wname = str(name)
        lo, hi = float(min_val), float(max_val)
        if hi < lo:
            lo, hi = hi, lo
        st = abs(float(step)) if step else 1.0
        is_int = (
            isinstance(min_val, int)
            and isinstance(max_val, int)
            and isinstance(value, int)
            and isinstance(step, int)
            and not isinstance(min_val, bool)
            and not isinstance(max_val, bool)
            and not isinstance(value, bool)
            and not isinstance(step, bool)
        )
        with self._lock:
            existing = self._widgets.get(wname)
            raw_v = existing["value"] if existing is not None else value
            try:
                num_v = float(raw_v)
            except (TypeError, ValueError):
                num_v = float(value)
            num_v = max(lo, min(hi, num_v))
            final_v: Any = int(round(num_v)) if is_int else num_v
            self._widgets[wname] = {
                "kind": "slider",
                "name": wname,
                "min_val": int(lo) if is_int else lo,
                "max_val": int(hi) if is_int else hi,
                "value": final_v,
                "step": int(st) if is_int else st,
            }
            return final_v

    def register_dropdown(
        self,
        name: str,
        options: Sequence[Any],
        value: Any = None,
    ) -> Any:
        wname = str(name)
        opts = list(options) if options is not None else []
        default_v = value if value is not None else (opts[0] if opts else "")
        with self._lock:
            existing = self._widgets.get(wname)
            cur_v = existing["value"] if existing is not None else default_v
            if opts and cur_v not in opts:
                cur_v = default_v if default_v in opts else opts[0]
            self._widgets[wname] = {
                "kind": "dropdown",
                "name": wname,
                "options": opts,
                "value": cur_v,
            }
            return cur_v

    def register_checkbox(self, name: str, value: bool = False) -> bool:
        wname = str(name)
        with self._lock:
            existing = self._widgets.get(wname)
            cur_v = bool(existing["value"]) if existing is not None else bool(value)
            self._widgets[wname] = {
                "kind": "checkbox",
                "name": wname,
                "value": cur_v,
            }
            return cur_v

    def set_value(self, name: str, value: Any) -> Dict[str, Any]:
        wname = str(name)
        with self._lock:
            spec = self._widgets.get(wname)
            if spec is None:
                spec = {"kind": "custom", "name": wname, "value": value}
                self._widgets[wname] = spec
            elif spec["kind"] == "checkbox":
                spec["value"] = bool(value)
            elif spec["kind"] == "slider":
                lo, hi = float(spec["min_val"]), float(spec["max_val"])
                clamped = max(lo, min(hi, float(value)))
                is_int = isinstance(spec["min_val"], int) and isinstance(spec["max_val"], int) and isinstance(spec["step"], int)
                spec["value"] = int(round(clamped)) if is_int else clamped
            elif spec["kind"] == "dropdown":
                opts = spec.get("options") or []
                if opts and value not in opts:
                    raise ValueError(f"Dropdown value {value!r} not in options {opts!r}")
                spec["value"] = value
            else:
                spec["value"] = value
            out_spec = dict(spec)
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(wname, out_spec["value"])
            except Exception as exc:
                log_suppressed(_logger, f"Reactive widget listener failed for {wname!r}", exc)
        return out_spec

    def get_all(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._widgets.items()}


_DEFAULT_WIDGET_REGISTRY = ReactiveWidgetRegistry()


def mw_slider(
    name: str,
    min_val: float,
    max_val: float,
    value: float,
    step: float = 1,
    *,
    registry: Optional[ReactiveWidgetRegistry] = None,
) -> Any:
    """Declare a reactive numeric slider widget and return its current value."""
    reg = registry if registry is not None else _DEFAULT_WIDGET_REGISTRY
    return reg.register_slider(name, min_val, max_val, value, step=step)


def mw_dropdown(
    name: str,
    options: Sequence[Any],
    value: Any = None,
    *,
    registry: Optional[ReactiveWidgetRegistry] = None,
) -> Any:
    """Declare a reactive dropdown selector widget and return its current value."""
    reg = registry if registry is not None else _DEFAULT_WIDGET_REGISTRY
    return reg.register_dropdown(name, options, value=value)


def mw_checkbox(
    name: str,
    value: bool = False,
    *,
    registry: Optional[ReactiveWidgetRegistry] = None,
) -> bool:
    """Declare a reactive boolean checkbox widget and return its current value."""
    reg = registry if registry is not None else _DEFAULT_WIDGET_REGISTRY
    return reg.register_checkbox(name, value=value)


def _sanitize_debug_locals(frame_locals: Dict[str, Any], max_items: int = 40, max_len: int = 120) -> Dict[str, str]:
    """Produce a safe, bounded string snapshot of user local variables in a debug frame."""
    snap: Dict[str, str] = {}
    if not isinstance(frame_locals, dict):
        return snap
    count = 0
    for key in sorted(frame_locals.keys()):
        if not isinstance(key, str) or key.startswith("_"):
            continue
        if key in ("mw_slider", "mw_dropdown", "mw_checkbox"):
            continue
        val = frame_locals[key]
        if isinstance(val, types.ModuleType):
            continue
        try:
            rendered = repr(val)
        except Exception as exc:
            rendered = f"<unprintable {type(val).__name__}: {exc}>"
        if len(rendered) > max_len:
            rendered = rendered[: max_len - 3] + "..."
        snap[key] = rendered
        count += 1
        if count >= max_items:
            break
    return snap


class NotebookDebugger(bdb.Bdb):
    """
    Deterministic, headless-safe step-through debugger built on Python stdlib `bdb.Bdb`.

    Supports line breakpoints (`set_breakpoint`, `clear_breakpoints`), deterministic
    step trace capture (`run_debug`) with wall-clock timeout and max-step ceilings,
    sanitized `locals_snapshot` and cumulative `stdout` per frame, and interactive
    `step_over()` / `continue_to_breakpoint()` traversal over captured steps.
    """

    _DEBUG_FILENAME = "<notebook-debug>"

    def __init__(self, skip: Optional[Sequence[str]] = None) -> None:
        super().__init__(skip=skip)
        self._bp_lines: Set[int] = set()
        self._steps: List[Dict[str, Any]] = []
        self._cursor: int = -1
        self._source_lines: List[str] = []
        self._stdout_buf: Optional[io.StringIO] = None
        self._deadline: float = 0.0
        self._max_steps: int = 500
        self._timed_out: bool = False
        self._truncated: bool = False
        self._last_error: Optional[str] = None
        self._run_lock = threading.RLock()

    def set_breakpoint(self, lineno: int) -> None:
        """Register a 1-based line breakpoint for the next `run_debug()` session."""
        ln = int(lineno)
        if ln < 1:
            raise ValueError(f"Breakpoint line number must be >= 1, got {lineno!r}")
        self._bp_lines.add(ln)

    def clear_breakpoints(self) -> None:
        """Remove all registered line breakpoints."""
        self._bp_lines.clear()
        self.clear_all_breaks()

    def toggle_breakpoint(self, lineno: int) -> bool:
        """Toggle breakpoint on 1-based `lineno` and return its new active state."""
        ln = int(lineno)
        if ln < 1:
            raise ValueError(f"Breakpoint line number must be >= 1, got {lineno!r}")
        if ln in self._bp_lines:
            self._bp_lines.remove(ln)
            return False
        self._bp_lines.add(ln)
        return True

    def get_breakpoints(self) -> List[int]:
        """Return sorted list of active 1-based breakpoint line numbers."""
        return sorted(self._bp_lines)

    def stop_here(self, frame: Any) -> bool:
        """Stop on every line executed inside `<notebook-debug>` without descending into stdlib."""
        return bool(frame is not None and frame.f_code.co_filename == self._DEBUG_FILENAME)

    def break_here(self, frame: Any) -> bool:
        """Return True when `frame` is at a registered breakpoint inside `<notebook-debug>`."""
        return bool(
            frame is not None
            and frame.f_code.co_filename == self._DEBUG_FILENAME
            and int(frame.f_lineno) in self._bp_lines
        )

    def user_line(self, frame: Any) -> None:
        """Capture deterministic step trace frame (lineno, event, locals_snapshot, stdout)."""
        if frame.f_code.co_filename != self._DEBUG_FILENAME:
            return
        if self._deadline > 0.0 and time.monotonic() > self._deadline:
            self._timed_out = True
            self.set_quit()
            raise bdb.BdbQuit()
        if len(self._steps) >= self._max_steps:
            self._truncated = True
            self.set_quit()
            raise bdb.BdbQuit()

        lineno = int(frame.f_lineno)
        is_bp = lineno in self._bp_lines
        src_ln = (
            self._source_lines[lineno - 1]
            if 1 <= lineno <= len(self._source_lines)
            else ""
        )
        stdout_so_far = self._stdout_buf.getvalue() if self._stdout_buf is not None else ""
        self._steps.append(
            {
                "step_index": len(self._steps),
                "lineno": lineno,
                "event": "breakpoint" if is_bp else "line",
                "is_breakpoint": is_bp,
                "function": str(frame.f_code.co_name or "<module>"),
                "source_line": src_ln,
                "locals_snapshot": _sanitize_debug_locals(frame.f_locals),
                "stdout": stdout_so_far,
            }
        )

    def user_exception(self, frame: Any, exc_info: Any) -> None:
        """Record an exception frame when user code raises an error during debugging."""
        if frame.f_code.co_filename != self._DEBUG_FILENAME:
            return
        exc_type, exc_val, _tb = exc_info
        if exc_type is bdb.BdbQuit:
            return
        lineno = int(frame.f_lineno)
        stdout_so_far = self._stdout_buf.getvalue() if self._stdout_buf is not None else ""
        self._last_error = f"{exc_type.__name__}: {exc_val}"
        self._steps.append(
            {
                "step_index": len(self._steps),
                "lineno": lineno,
                "event": "exception",
                "is_breakpoint": lineno in self._bp_lines,
                "function": str(frame.f_code.co_name or "<module>"),
                "source_line": (
                    self._source_lines[lineno - 1]
                    if 1 <= lineno <= len(self._source_lines)
                    else ""
                ),
                "locals_snapshot": _sanitize_debug_locals(frame.f_locals),
                "stdout": stdout_so_far,
                "error": self._last_error,
            }
        )

    def run_debug(
        self,
        code: str,
        namespace: Optional[Dict[str, Any]] = None,
        *,
        timeout_sec: float = 5.0,
        max_steps: int = 500,
    ) -> Dict[str, Any]:
        """Run `code` under `bdb.Bdb` with timeout/step guards and return captured trace."""
        with self._run_lock:
            self._steps = []
            self._cursor = -1
            self._source_lines = str(code or "").splitlines()
            self._stdout_buf = io.StringIO()
            self._deadline = time.monotonic() + max(0.05, float(timeout_sec))
            self._max_steps = max(1, int(max_steps))
            self._timed_out = False
            self._truncated = False
            self._last_error = None

            ns: Dict[str, Any] = namespace if namespace is not None else {}
            ns.setdefault("__name__", "__main__")
            ns.setdefault("__builtins__", __builtins__)
            ns.setdefault("mw_slider", mw_slider)
            ns.setdefault("mw_dropdown", mw_dropdown)
            ns.setdefault("mw_checkbox", mw_checkbox)

            try:
                compiled = compile(str(code or ""), self._DEBUG_FILENAME, "exec")
            except SyntaxError as exc:
                self._last_error = f"SyntaxError: {exc}"
                return {
                    "ok": False,
                    "steps": [],
                    "breakpoints": sorted(self._bp_lines),
                    "breakpoints_hit": [],
                    "stdout": "",
                    "final_locals": _sanitize_debug_locals(ns),
                    "error": self._last_error,
                    "timed_out": False,
                    "truncated": False,
                    "step_count": 0,
                }

            self.reset()
            self.clear_all_breaks()
            for bp_ln in sorted(self._bp_lines):
                self.set_break(self._DEBUG_FILENAME, bp_ln)

            ok = True
            old_stdout = sys.stdout
            sys.stdout = self._stdout_buf
            try:
                self.run(compiled, ns, ns)
            except bdb.BdbQuit as exc:
                log_suppressed(_logger, "NotebookDebugger terminated via BdbQuit", exc)
            except Exception as exc:
                ok = False
                self._last_error = f"{type(exc).__name__}: {exc}"
            finally:
                sys.settrace(None)
                sys.stdout = old_stdout

            if self._timed_out:
                ok = False
                self._last_error = (
                    f"TimeoutError: Debug execution exceeded {float(timeout_sec):.2f}s"
                )

            stdout_final = self._stdout_buf.getvalue()
            if self._steps:
                self._steps[-1]["stdout"] = stdout_final
                self._steps[-1]["locals_snapshot"] = _sanitize_debug_locals(ns)
                self._cursor = 0

            bp_hit = [int(s["lineno"]) for s in self._steps if s.get("is_breakpoint")]
            return {
                "ok": ok and not self._timed_out,
                "steps": [dict(s) for s in self._steps],
                "breakpoints": sorted(self._bp_lines),
                "breakpoints_hit": bp_hit,
                "stdout": stdout_final,
                "final_locals": _sanitize_debug_locals(ns),
                "error": self._last_error,
                "timed_out": self._timed_out,
                "truncated": self._truncated,
                "step_count": len(self._steps),
            }

    def current_frame(self) -> Optional[Dict[str, Any]]:
        """Return the currently selected debug trace frame, or None."""
        if 0 <= self._cursor < len(self._steps):
            return dict(self._steps[self._cursor])
        return None

    def reset_cursor(self) -> None:
        """Reset step traversal cursor to the first captured frame (or -1 if empty)."""
        self._cursor = 0 if self._steps else -1

    def step_over(self) -> Optional[Dict[str, Any]]:
        """Advance cursor by one captured debug frame and return it (None past the end)."""
        if not self._steps:
            return None
        next_idx = self._cursor + 1
        if next_idx >= len(self._steps):
            return None
        self._cursor = next_idx
        return dict(self._steps[self._cursor])

    def continue_to_breakpoint(self) -> Optional[Dict[str, Any]]:
        """Advance cursor to the next captured breakpoint frame (or final frame if none)."""
        if not self._steps:
            return None
        start = max(0, self._cursor + 1)
        for idx in range(start, len(self._steps)):
            if self._steps[idx].get("is_breakpoint"):
                self._cursor = idx
                return dict(self._steps[idx])
        if self._cursor < len(self._steps) - 1:
            self._cursor = len(self._steps) - 1
            return dict(self._steps[self._cursor])
        return None


def _probe_binary_version(executable: str, kind: str) -> str:
    """Safely probe a local Python or Rscript executable version with 2s timeout."""
    try:
        if os.path.realpath(executable) == os.path.realpath(sys.executable):
            return platform.python_version()
    except OSError as exc:
        log_suppressed(_logger, f"realpath check failed for {executable!r}", exc)
    try:
        proc = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.0,
            check=False,
        )
        raw = (proc.stdout or proc.stderr or "").strip()
        m = re.search(r"(\d+\.\d+(?:\.\d+)?)", raw)
        if m:
            return m.group(1)
        return raw.splitlines()[0][:40] if raw else "unknown"
    except Exception as exc:
        log_suppressed(_logger, f"Version probe failed for {kind} executable {executable!r}", exc)
        return "unknown"


def _find_python_in_env_dir(env_dir: pathlib.Path) -> Optional[pathlib.Path]:
    """Locate a Python binary inside a venv/conda/uv environment directory."""
    candidates = (
        env_dir / "bin" / "python3",
        env_dir / "bin" / "python",
        env_dir / "Scripts" / "python.exe",
        env_dir / "python.exe",
    )
    for cand in candidates:
        if cand.is_file() and os.access(str(cand), os.X_OK):
            return cand
    return None


def discover_local_environments(
    search_roots: Optional[Sequence[str]] = None,
) -> List[Dict[str, str]]:
    """
    Scan strictly local filesystem paths (zero network calls) for Python & R
    environments: current `sys.executable`, `venv`/`.venv`, `uv`, `conda`/`mamba`,
    and `Rscript` binaries.

    Returns a deduplicated list of dicts: `{name, kind, executable, version}`.
    """
    found: List[Dict[str, str]] = []
    seen_real: Set[str] = set()

    def _add_env(name: str, kind: str, exe_path: str) -> None:
        if not exe_path or not os.path.isfile(exe_path):
            return
        try:
            real_p = os.path.realpath(exe_path)
        except OSError as exc:
            log_suppressed(_logger, f"Could not resolve realpath for {exe_path!r}", exc)
            real_p = os.path.abspath(exe_path)
        if real_p in seen_real:
            return
        seen_real.add(real_p)
        found.append(
            {
                "name": str(name),
                "kind": str(kind),
                "executable": os.path.abspath(exe_path),
                "version": _probe_binary_version(exe_path, kind),
            }
        )

    # 1. Current active Python runtime
    if sys.executable and os.path.isfile(sys.executable):
        _add_env("Current Python", "python", sys.executable)

    # 2. Local virtualenvs under search_roots (defaults to cwd)
    roots: List[pathlib.Path] = []
    if search_roots is not None:
        for r in search_roots:
            rp = pathlib.Path(str(r)).expanduser()
            if rp.is_dir():
                roots.append(rp)
    else:
        roots.append(pathlib.Path.cwd())

    for root in roots:
        # Direct venv directories inside root
        for sub_name in (".venv", "venv", "env", ".env"):
            cand_dir = root / sub_name
            if cand_dir.is_dir():
                py_bin = _find_python_in_env_dir(cand_dir)
                if py_bin is not None:
                    kind = "uv" if (cand_dir / "pyvenv.cfg").is_file() and "uv" in (cand_dir / "pyvenv.cfg").read_text(encoding="utf-8", errors="ignore").lower() else "venv"
                    _add_env(f"{root.name}/{sub_name}", kind, str(py_bin))
        # Direct conda-like envs/ directory inside explicit search_roots
        envs_sub = root / "envs"
        if envs_sub.is_dir():
            for child in sorted(envs_sub.iterdir()):
                if child.is_dir():
                    py_bin = _find_python_in_env_dir(child)
                    if py_bin is not None:
                        _add_env(f"conda:{child.name}", "conda", str(py_bin))
                    r_bin = child / "bin" / "Rscript"
                    if r_bin.is_file() and os.access(str(r_bin), os.X_OK):
                        _add_env(f"R ({child.name})", "r", str(r_bin))
        # Direct Rscript inside search_roots/bin
        r_direct = root / "bin" / "Rscript"
        if r_direct.is_file() and os.access(str(r_direct), os.X_OK):
            _add_env(f"R ({root.name})", "r", str(r_direct))

    # 3. Active CONDA_PREFIX / standard user conda & mamba locations (only when using default scan)
    conda_prefix = os.environ.get("CONDA_PREFIX", "").strip()
    if conda_prefix and os.path.isdir(conda_prefix):
        py_bin = _find_python_in_env_dir(pathlib.Path(conda_prefix))
        if py_bin is not None:
            _add_env(f"conda:{os.path.basename(conda_prefix)}", "conda", str(py_bin))

    if search_roots is None:
        home = pathlib.Path.home()
        for conda_base_name in ("miniconda3", "anaconda3", "miniforge3", "mambaforge", "micromamba"):
            envs_dir = home / conda_base_name / "envs"
            if envs_dir.is_dir():
                try:
                    for child in sorted(envs_dir.iterdir()):
                        if child.is_dir():
                            py_bin = _find_python_in_env_dir(child)
                            if py_bin is not None:
                                _add_env(f"{conda_base_name}:{child.name}", "conda", str(py_bin))
                except OSError as exc:
                    log_suppressed(_logger, f"Skipping unreadable conda env dir {envs_dir}", exc)

        # uv managed Python installs
        uv_dir_env = os.environ.get("UV_PYTHON_INSTALL_DIR", "").strip()
        uv_dir = pathlib.Path(uv_dir_env) if uv_dir_env else (home / ".local" / "share" / "uv" / "python")
        if uv_dir.is_dir():
            try:
                for child in sorted(uv_dir.iterdir()):
                    if child.is_dir():
                        py_bin = _find_python_in_env_dir(child)
                        if py_bin is not None:
                            _add_env(f"uv:{child.name}", "uv", str(py_bin))
            except OSError as exc:
                log_suppressed(_logger, f"Skipping unreadable uv python dir {uv_dir}", exc)

    # 4. System Rscript binary on PATH
    sys_r = shutil.which("Rscript")
    if sys_r:
        _add_env("System Rscript", "r", sys_r)

    return found


__all__ = [
    "NotebookCell",
    "NotebookDebugger",
    "NotebookDocument",
    "PersistentPythonKernel",
    "PersistentRKernel",
    "ReactiveWidgetRegistry",
    "discover_local_environments",
    "mw_checkbox",
    "mw_dropdown",
    "mw_slider",
    "render_outputs_to_html",
]
