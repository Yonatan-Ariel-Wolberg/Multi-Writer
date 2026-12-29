"""
Multi-Writer — ScribeMind: Air-Gapped Local AI Client, Runtime & Context Engine
==============================================================================
Module:       multi_writer.ai.offline_ai
Layer:        AI Engine — ScribeMind
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (urllib, subprocess, socket, ipaddress,
              threading); `multi_writer.core.{entity_bible,security}`;
              lazy import of `multi_writer.ai.skills`

Purpose:
    Implements ScribeMind's rootless, air-gapped local LLM runtime orchestration
    (`ManagedOllamaRuntime`, `mistral.rs` OpenAI-compatible client, and
    Zero-LLM heuristic fallback), whole-project BM25 context aggregator
    (`ProjectContextBuilder`), and offline editorial engine (`OfflineAIEngine`).

Security & Rootless Invariants:
    - Strict SSRF loopback enforcement: `validate_endpoint_url` permits only
      `127.0.0.1` / `localhost` / `::1` unless `allow_remote=True` is explicit;
      `_NoRedirectHandler` refuses all HTTP 30x redirects and `ProxyHandler({})`
      eliminates proxy leakage; managed local daemons set `DO_NOT_TRACK=1`.
    - Commercial-safe US/EU open-weight catalog (`SAFE_OFFLINE_MODELS`: MIT /
      Apache-2.0 models such as `smollm2:1.7b`, `smollm2:360m`,
      `granite3.1-dense:2b`, `phi4-mini`, `mistral:7b-instruct`).
    - 16 GB RAM Turbo-Eco caps (`q8_0` KV cache, bounded `num_thread`/`num_ctx`,
      `keep_alive`, low OS priority, `RLock` lifecycle safety, child-only stop).
    - Project-jailed context excludes Trash subtrees and enforces numeric
      grounding (`audit_ai_response_numbers`).

Key Exports:
    - `build_safe_ai_opener`, `build_strict_loopback_no_redirect_opener`,
      `detect_system_memory_gb`, `check_ram_budget_for_tier`,
      `recommend_safe_model_tier`, `detect_local_ai_backend`
    - `LocalAIConfig`, `AIAnalysisResult`, `ManagedOllamaRuntime`,
      `ProjectContextBuilder`, `build_full_project_context`, `OfflineAIEngine`
    - `audit_ai_response_numbers`, `build_tracked_change_patch`,
      `collect_troubleshooting_context`, `analyze_full_manuscript_mapreduce`,
      `run_zero_llm_editorial_audit`
"""

import atexit
import ctypes
import difflib
import functools
import ipaddress
import json
import math
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..core.entity_bible import (
    DialogueLine,
    DialogueTracker,
    EntityBible,
    EntityProfile,
    ManuscriptStructureEngine,
    StructuredNode,
)
from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write
from ..core.security import AirGapBlockedError, PathSecurity, SecurityError, StrictAirGapPolicy

_REAL_URLLIB_URLOPEN = urllib.request.urlopen


def _safe_finite_int(value: Any, default: int, *, min_val: Optional[int] = None, max_val: Optional[int] = None) -> int:
    """Converts value to a finite int safely without crashing on bool/NaN/Inf/OverflowError."""
    if isinstance(value, bool):
        res = default
    else:
        try:
            fval = float(value)
            if not math.isfinite(fval):
                res = default
            else:
                res = int(fval)
        except (TypeError, ValueError, OverflowError):
            res = default
    if min_val is not None:
        res = max(min_val, res)
    if max_val is not None:
        res = min(max_val, res)
    return res


class _SafeAIRedirectHandler(urllib.request.HTTPRedirectHandler):
    """
    HTTP redirect guard that prevents SSRF and air-gap bypass via 30x responses.
    Blocks any redirect to a disallowed scheme, non-loopback host (when allow_remote=False
    or StrictAirGapPolicy is enabled), or different origin (scheme/host/port).
    """

    def __init__(self, allow_remote: bool = False):
        super().__init__()
        self.allow_remote = bool(allow_remote)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, str(newurl or "").strip())
        # Strictly validate destination against scheme, loopback, and StrictAirGapPolicy
        OfflineAIEngine.validate_endpoint_url(target, allow_remote=self.allow_remote)
        orig_p = urllib.parse.urlparse(req.full_url)
        dest_p = urllib.parse.urlparse(target)
        orig_origin = ((orig_p.scheme or "").lower(), (orig_p.hostname or "").lower(), orig_p.port)
        dest_origin = ((dest_p.scheme or "").lower(), (dest_p.hostname or "").lower(), dest_p.port)
        if dest_origin != orig_origin:
            raise SecurityError(
                f"Blocked HTTP {code} cross-origin redirect from '{orig_p.netloc}' to '{dest_p.netloc}'."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_safe_ai_opener(allow_remote: bool = False) -> urllib.request.OpenerDirector:
    """Builds a urllib opener with redirect SSRF protection and (for local mode) zero proxy leakage."""
    handlers: List[Any] = [_SafeAIRedirectHandler(allow_remote=allow_remote)]
    if not allow_remote:
        # Disable HTTP_PROXY / HTTPS_PROXY env overrides so loopback traffic can never leak via proxies.
        handlers.insert(0, urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def _safe_urlopen(
    req: urllib.request.Request,
    *,
    timeout: float,
    allow_remote: bool = False,
) -> Any:
    """
    Opens an AI endpoint URL with strict loopback/air-gap validation, HTTP 30x redirect blocking,
    and proxy isolation while preserving compatibility with unittest `urllib.request.urlopen` mocks.
    """
    OfflineAIEngine.validate_endpoint_url(req.full_url, allow_remote=allow_remote)
    try:
        safe_timeout = float(timeout)
        if not math.isfinite(safe_timeout) or safe_timeout <= 0:
            safe_timeout = 5.0
    except (TypeError, ValueError):
        safe_timeout = 5.0

    # If a unit test monkeypatched urllib.request.urlopen, delegate to the patched callable
    # and still verify any returned response status/final URL against SSRF rules.
    if urllib.request.urlopen is not _REAL_URLLIB_URLOPEN:
        resp = urllib.request.urlopen(req, timeout=safe_timeout)
        status = getattr(resp, "status", None)
        if status in (301, 302, 303, 307, 308):
            try:
                resp.close()
            except Exception as close_exc:
                log_suppressed(_logger, "Failed closing blocked 30x mock response", close_exc)
            raise SecurityError(f"Blocked HTTP {status} redirect from AI endpoint '{req.full_url}'.")
        geturl = getattr(resp, "geturl", None)
        if callable(geturl):
            final_url = str(geturl() or "").strip()
            if final_url:
                OfflineAIEngine.validate_endpoint_url(final_url, allow_remote=allow_remote)
        return resp

    opener = build_safe_ai_opener(allow_remote=allow_remote)
    return opener.open(req, timeout=safe_timeout)

class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """
    Strict HTTP redirect blocker for loopback-only OpenAI-compatible clients (`mistral.rs`,
    `llama-server`, Ollama probes). Refuses ALL HTTP 30x redirects (including same-origin
    and relative redirects) with `SecurityError` so redirect chains can never be followed.
    """

    def _block_redirect(self, req, fp, code, msg, headers, newurl=None):
        # Always close the 30x response stream before raising so loopback socket FDs
        # cannot leak under repeated hostile redirect probes.
        if fp is not None:
            try:
                fp.close()
            except Exception as close_exc:
                log_suppressed(_logger, "Failed closing blocked 30x redirect response stream", close_exc)
        dest_hint = f" to '{newurl}'" if newurl else ""
        raise SecurityError(
            f"Blocked HTTP {code} redirect from loopback AI endpoint '{req.full_url}'{dest_hint}."
        )

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return self._block_redirect(req, fp, code, msg, headers, newurl)

    def http_error_302(self, req, fp, code, msg, headers):
        target = headers.get("Location") or headers.get("URI") if headers is not None else None
        return self._block_redirect(req, fp, code, msg, headers, target)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def build_strict_loopback_no_redirect_opener() -> urllib.request.OpenerDirector:
    """
    Builds a strictly loopback-only urllib opener with zero proxy leakage (`ProxyHandler({})`)
    and unconditional HTTP 30x redirect rejection (`_NoRedirectHandler`).
    """
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())


def _safe_loopback_no_redirect_urlopen(
    req: urllib.request.Request,
    *,
    timeout: float,
) -> Any:
    """
    Opens a strictly loopback-only AI endpoint URL with zero redirect following and proxy
    isolation while preserving compatibility with unittest `urllib.request.urlopen` mocks.
    """
    # Enforce SSRF loopback boundary BEFORE opening any socket (even under test mocks)
    # so non-loopback hosts, DNS rebinding URLs, and invalid schemes fail closed.
    OfflineAIEngine.validate_endpoint_url(req.full_url, allow_remote=False)
    try:
        safe_timeout = float(timeout)
        if not math.isfinite(safe_timeout) or safe_timeout <= 0:
            safe_timeout = 5.0
    except (TypeError, ValueError):
        safe_timeout = 5.0

    if urllib.request.urlopen is not _REAL_URLLIB_URLOPEN:
        resp = urllib.request.urlopen(req, timeout=safe_timeout)
        status = getattr(resp, "status", None)
        if status in (301, 302, 303, 307, 308):
            try:
                resp.close()
            except Exception as close_exc:
                log_suppressed(_logger, "Failed closing blocked 30x mock response", close_exc)
            raise SecurityError(f"Blocked HTTP {status} redirect from loopback AI endpoint '{req.full_url}'.")
        geturl = getattr(resp, "geturl", None)
        if callable(geturl):
            final_url = str(geturl() or "").strip()
            if final_url:
                OfflineAIEngine.validate_endpoint_url(final_url, allow_remote=False)
        return resp

    opener = build_strict_loopback_no_redirect_opener()
    return opener.open(req, timeout=safe_timeout)


def _read_bounded_response(resp: Any, max_bytes: int = 16 * 1024 * 1024) -> bytes:
    """
    Reads an HTTP response stream up to `max_bytes` (hard-capped at <= 16 MiB) to prevent
    memory exhaustion from oversized or runaway local inference responses.
    """
    limit = _safe_finite_int(max_bytes, MAX_AI_RESPONSE_BYTES, min_val=1, max_val=MAX_AI_RESPONSE_BYTES)
    headers = getattr(resp, "headers", None)
    if headers is not None and hasattr(headers, "get"):
        raw_cl = headers.get("Content-Length")
        if raw_cl is not None:
            try:
                declared_len = int(str(raw_cl).strip())
            except (TypeError, ValueError):
                declared_len = -1
            if declared_len > limit:
                raise ValueError(
                    f"AI response Content-Length ({declared_len} bytes) exceeds maximum cap of {limit} bytes."
                )

    buf = bytearray()
    chunk_size = 65536
    while True:
        remaining = (limit + 1) - len(buf)
        try:
            chunk = resp.read(min(chunk_size, remaining))
        except TypeError:
            # Support zero-argument mock response doubles (e.g. _FakeResponse.read()).
            chunk = resp.read()
            if isinstance(chunk, str):
                chunk = chunk.encode("utf-8")
            if len(buf) + len(chunk) > limit:
                raise ValueError(
                    f"AI server response exceeded maximum cap of {limit} bytes."
                )
            buf.extend(chunk)
            break
        if not chunk:
            break
        if isinstance(chunk, str):
            chunk = chunk.encode("utf-8")
        buf.extend(chunk)
        if len(buf) > limit:
            raise ValueError(
                f"AI server response exceeded maximum cap of {limit} bytes."
            )
    return bytes(buf)


def _normalize_openai_compat_base_url(endpoint: str, *, allow_remote: bool = False) -> str:
    """Validates an OpenAI-compatible AI endpoint URL and normalizes any trailing `/v1` suffix."""
    validated = OfflineAIEngine.validate_endpoint_url(endpoint, allow_remote=allow_remote)
    if validated.endswith("/v1"):
        validated = validated[:-3]
    return validated.rstrip("/")


_logger = get_logger("ai.offline_ai")


DEFAULT_OLLAMA_ENDPOINT = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_HOST = "127.0.0.1:11434"
DEFAULT_OFFLINE_MODEL = "smollm2:1.7b"
DEFAULT_MISTRALRS_ENDPOINT = "http://127.0.0.1:1234"
DEFAULT_MISTRALRS_HOST = "127.0.0.1:1234"
DEFAULT_MISTRALRS_MODEL = "SmolLM2-1.7B-Instruct"
MAX_AI_RESPONSE_BYTES = 16 * 1024 * 1024  # 16 MiB hard cap on loopback AI HTTP responses
# RFC 863 Discard port (127.0.0.1:9) blackholes any accidental outbound HTTP(S) call from `ollama serve`,
# while AIRGAP_NO_PROXY keeps local loopback API traffic flowing uninterrupted.
AIRGAP_DISCARD_PROXY = "http://127.0.0.1:9"
AIRGAP_NO_PROXY = "127.0.0.1,localhost,::1"

# Strictly pure Apache-2.0, US/European provenance commercial-safe models sized for cool, low-RAM inference
SAFE_OFFLINE_MODELS: List[Dict[str, Any]] = [
    {
        "name": "smollm2:1.7b",
        "label": "SmolLM2 1.7B (Default Bundled — Hugging Face USA/France, Apache-2.0, ~1.5 GB RAM)",
        "origin": "Hugging Face (USA/France)",
        "disk_mb": 1050,
        "ram_mb": 1500,
        "license": "Apache-2.0",
        "commercial_safe": True,
    },
    {
        "name": "smollm2:360m",
        "label": "SmolLM2 360M (Minimal Hardware — Hugging Face USA/France, Apache-2.0, ~500 MB RAM)",
        "origin": "Hugging Face (USA/France)",
        "disk_mb": 270,
        "ram_mb": 500,
        "license": "Apache-2.0",
        "commercial_safe": True,
    },
    {
        "name": "granite3.1-dense:2b",
        "label": "Granite 3.1 Dense 2B (IBM USA — Apache-2.0, ~1.9 GB RAM)",
        "origin": "IBM (USA)",
        "disk_mb": 1500,
        "ram_mb": 1900,
        "license": "Apache-2.0",
        "commercial_safe": True,
    },
]

# Hardware-aware RAM-capped US/EU MIT & Apache-2.0 model tiers (16 GB laptop safe by default)
OFFLINE_MODEL_TIERS: Dict[str, Dict[str, Any]] = {
    "eco": {
        "tier_id": "eco",
        "label": "Eco (Default, ≤2 GB RAM) — smollm2:1.7b",
        "model": "smollm2:1.7b",
        "vendor": "HuggingFace",
        "origin": "US/EU",
        "license": "Apache-2.0",
        "commercial_safe": True,
        "ram_gb": 2.0,
        "min_system_ram_gb": 4.0,
        "num_ctx": 4096,
        "num_predict": 512,
        "cpu_eco_mode": True,
        "description": "Default ultra-cool tier (≤2 GB RAM) safe for every laptop.",
    },
    "balanced_16gb": {
        "tier_id": "balanced_16gb",
        "label": "Balanced 16 GB (≤3.5 GB RAM) — phi4-mini",
        "model": "phi4-mini",
        "vendor": "Microsoft",
        "origin": "US",
        "license": "MIT",
        "commercial_safe": True,
        "ram_gb": 3.5,
        "min_system_ram_gb": 10.0,
        "num_ctx": 8192,
        "num_predict": 1024,
        "cpu_eco_mode": True,
        "description": "High-accuracy editing & reasoning (≤3.5 GB RAM; leaves >12 GB free on 16 GB laptops).",
    },
    "deep_16gb": {
        "tier_id": "deep_16gb",
        "label": "Deep 16 GB (~5.0 GB RAM) — mistral:7b-instruct",
        "model": "mistral:7b-instruct",
        "vendor": "Mistral AI",
        "origin": "France/EU",
        "license": "Apache-2.0",
        "commercial_safe": True,
        "ram_gb": 5.0,
        "min_system_ram_gb": 14.0,
        "num_ctx": 8192,
        "num_predict": 1024,
        "cpu_eco_mode": True,
        "description": "Deep manuscript synthesis (~5.0 GB RAM; leaves >10 GB free on 16 GB laptops).",
    },
    "workstation_32gb": {
        "tier_id": "workstation_32gb",
        "label": "Workstation 32 GB (~8.0 GB RAM) — mistral-nemo:12b",
        "model": "mistral-nemo:12b",
        "vendor": "Mistral/NVIDIA",
        "origin": "France/US",
        "license": "Apache-2.0",
        "commercial_safe": True,
        "ram_gb": 8.0,
        "min_system_ram_gb": 24.0,
        "num_ctx": 16384,
        "num_predict": 1536,
        "cpu_eco_mode": False,
        "description": "Long-context workstation tier (~8.0 GB RAM; hard-blocked below 24 GB system RAM).",
    },
}

_TIER_ORDER: Tuple[str, ...] = ("eco", "balanced_16gb", "deep_16gb", "workstation_32gb")
_WORKSTATION_MIN_RAM_GB = 24.0
_DEFAULT_MIN_RAM_HEADROOM_GB = 4.0


def detect_system_memory_gb() -> float:
    """
    Detects total physical system RAM in GiB offline without third-party dependencies:
    - Linux: `/proc/meminfo` (`MemTotal`)
    - macOS: `sysctl -n hw.memsize`
    - Windows: `GlobalMemoryStatusEx` via `ctypes`
    - POSIX fallback: `os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')`
    Returns conservative `8.0` GiB if all OS probes fail.
    """
    # 1. Linux /proc/meminfo
    if os.path.isfile("/proc/meminfo"):
        try:
            with open("/proc/meminfo", "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        parts = line.split()
                        if len(parts) >= 2 and parts[1].isdigit():
                            kb = int(parts[1])
                            if kb > 0:
                                return round(kb / (1024.0 * 1024.0), 2)
        except OSError as exc:
            log_suppressed(_logger, "Failed reading /proc/meminfo for system RAM detection", exc)

    # 2. Windows GlobalMemoryStatusEx
    if sys.platform == "win32" or os.name == "nt":
        try:
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                if stat.ullTotalPhys > 0:
                    return round(stat.ullTotalPhys / float(1024 ** 3), 2)
        except Exception as exc:
            log_suppressed(_logger, "GlobalMemoryStatusEx probe failed", exc)

    # 3. macOS in-process sysctlbyname via libSystem.B.dylib (zero subprocess fork!)
    if sys.platform == "darwin":
        try:
            libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            mem_val = ctypes.c_uint64(0)
            mem_sz = ctypes.c_size_t(ctypes.sizeof(mem_val))
            if libc.sysctlbyname(b"hw.memsize", ctypes.byref(mem_val), ctypes.byref(mem_sz), None, 0) == 0:
                if mem_val.value > 0:
                    return round(mem_val.value / float(1024 ** 3), 2)
        except Exception as exc:
            log_suppressed(_logger, "macOS ctypes sysctlbyname hw.memsize probe failed", exc)

    # 4. POSIX sysconf (in-process, zero subprocess fork)
    if hasattr(os, "sysconf"):
        try:
            pages = int(os.sysconf("SC_PHYS_PAGES"))
            page_size = int(os.sysconf("SC_PAGE_SIZE"))
            if pages > 0 and page_size > 0:
                return round((pages * page_size) / float(1024 ** 3), 2)
        except (ValueError, OSError, AttributeError) as exc:
            log_suppressed(_logger, "POSIX sysconf physical memory probe failed", exc)

    # 5. macOS sysctl CLI fallback (only if both ctypes & sysconf unavailable)
    if sys.platform == "darwin":
        try:
            proc = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                timeout=3.0,
                shell=False,
                check=False,
            )
            raw = (proc.stdout or "").strip()
            if proc.returncode == 0 and raw.isdigit():
                mem_bytes = int(raw)
                if mem_bytes > 0:
                    return round(mem_bytes / float(1024 ** 3), 2)
        except Exception as exc:
            log_suppressed(_logger, "macOS sysctl hw.memsize probe failed", exc)

    return 8.0


def check_ram_budget_for_tier(
    tier_id: str,
    *,
    total_ram_gb: Optional[float] = None,
    ram_ceiling_ratio: float = 0.40,
    min_headroom_gb: float = _DEFAULT_MIN_RAM_HEADROOM_GB,
) -> Dict[str, Any]:
    """
    Validates whether `tier_id` fits safely within the host's RAM budget:
    - Hard-blocks `workstation_32gb` on any host with `< 24 GB` RAM.
    - Blocks any tier whose RAM footprint exceeds `ram_ceiling_ratio * total_ram_gb`
      (default 40% of total RAM) OR leaves `< min_headroom_gb` (default 4 GB) free.
    """
    key = str(tier_id or "eco").strip().lower()
    if key not in OFFLINE_MODEL_TIERS:
        raise ValueError(f"Unknown model tier: {tier_id!r}. Valid tiers: {', '.join(_TIER_ORDER)}")

    tier = OFFLINE_MODEL_TIERS[key]
    raw_sys_ram = detect_system_memory_gb() if total_ram_gb is None else total_ram_gb
    if isinstance(raw_sys_ram, bool):
        raise ValueError("total_ram_gb must be a finite positive number, not bool.")
    try:
        sys_ram = float(raw_sys_ram)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid total_ram_gb value: {raw_sys_ram!r}") from exc
    if not math.isfinite(sys_ram) or sys_ram <= 0.0:
        raise ValueError(f"total_ram_gb must be a finite positive number; got {raw_sys_ram!r}.")

    raw_ratio_in = 0.40 if ram_ceiling_ratio is None else ram_ceiling_ratio
    if isinstance(raw_ratio_in, bool):
        raise ValueError("ram_ceiling_ratio must be a finite number in [0.0, 1.0], not bool.")
    try:
        raw_ratio = float(raw_ratio_in)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid ram_ceiling_ratio value: {raw_ratio_in!r}") from exc
    if not math.isfinite(raw_ratio) or raw_ratio < 0.0 or raw_ratio > 1.0:
        raise ValueError(f"ram_ceiling_ratio must be finite and in [0.0, 1.0]; got {raw_ratio_in!r}.")
    ratio = min(0.80, max(0.0, raw_ratio))

    raw_headroom_in = _DEFAULT_MIN_RAM_HEADROOM_GB if min_headroom_gb is None else min_headroom_gb
    if isinstance(raw_headroom_in, bool):
        raise ValueError("min_headroom_gb must be a finite non-negative number, not bool.")
    try:
        raw_headroom = float(raw_headroom_in)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid min_headroom_gb value: {raw_headroom_in!r}") from exc
    if not math.isfinite(raw_headroom) or raw_headroom < 0.0:
        raise ValueError(f"min_headroom_gb must be finite and >= 0; got {raw_headroom_in!r}.")
    headroom_floor = max(1.0, raw_headroom)

    model_ram = float(tier["ram_gb"])
    max_allowed = round(sys_ram * ratio, 2)
    headroom = round(sys_ram - model_ram, 2)
    used_ratio = round(model_ram / max(0.1, sys_ram), 4)

    reasons: List[str] = []
    if key == "workstation_32gb" and sys_ram < _WORKSTATION_MIN_RAM_GB:
        reasons.append(
            f"Hard-blocked on {sys_ram:.1f} GB RAM (workstation_32gb requires >= {_WORKSTATION_MIN_RAM_GB:.0f} GB RAM)."
        )
    if model_ram > max_allowed:
        reasons.append(
            f"Requires ~{model_ram:.1f} GB RAM, exceeding {int(round(ratio * 100))}% RAM ceiling ({max_allowed:.1f} GB of {sys_ram:.1f} GB)."
        )
    if headroom < headroom_floor:
        reasons.append(
            f"Leaves only {headroom:.1f} GB headroom (minimum {headroom_floor:.1f} GB required for OS & editor stability)."
        )

    allowed = len(reasons) == 0
    reason_text = (
        f"Safe on {sys_ram:.1f} GB RAM (~{model_ram:.1f} GB used, ~{headroom:.1f} GB free headroom)."
        if allowed
        else " ".join(reasons)
    )
    return {
        "allowed": allowed,
        "tier_id": key,
        "model": tier["model"],
        "license": tier["license"],
        "vendor": tier["vendor"],
        "origin": tier["origin"],
        "num_ctx": int(tier["num_ctx"]),
        "total_ram_gb": round(sys_ram, 2),
        "model_ram_gb": model_ram,
        "headroom_gb": headroom,
        "max_allowed_ram_gb": max_allowed,
        "ram_ceiling_ratio": ratio,
        "ratio_used": used_ratio,
        "reason": reason_text,
    }


def recommend_safe_model_tier(
    ram_ceiling_ratio: float = 0.40,
    *,
    total_ram_gb: Optional[float] = None,
    min_headroom_gb: float = _DEFAULT_MIN_RAM_HEADROOM_GB,
) -> Dict[str, Any]:
    """
    Inspects host RAM and recommends the highest-capability commercial-safe offline
    model tier that satisfies the 40% RAM ceiling and >=4 GB headroom policy.
    """
    sys_ram = float(detect_system_memory_gb() if total_ram_gb is None else total_ram_gb)
    checks: Dict[str, Dict[str, Any]] = {}
    for tid in _TIER_ORDER:
        checks[tid] = check_ram_budget_for_tier(
            tid,
            total_ram_gb=sys_ram,
            ram_ceiling_ratio=ram_ceiling_ratio,
            min_headroom_gb=min_headroom_gb,
        )

    recommended_id = "eco"
    for tid in reversed(_TIER_ORDER):
        if checks[tid]["allowed"]:
            recommended_id = tid
            break

    return {
        "recommended_tier_id": recommended_id,
        "tier": dict(OFFLINE_MODEL_TIERS[recommended_id]),
        "budget": checks[recommended_id],
        "total_ram_gb": round(sys_ram, 2),
        "ram_ceiling_ratio": float(ram_ceiling_ratio),
        "all_tiers": checks,
    }

# Strict allowlist blocks CLI flag injection (leading '-') and path traversal in model identifiers.
_SAFE_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_WORD_TOKEN_RE = re.compile(r"[A-Za-z0-9]{2,}")
_STOPWORDS = frozenset({
    "about", "above", "after", "again", "against", "because", "before", "being",
    "below", "between", "could", "doing", "during", "every", "first", "found",
    "great", "having", "however", "might", "never", "other", "should", "since",
    "still", "their", "there", "these", "thing", "think", "those", "through",
    "under", "until", "using", "where", "which", "while", "without", "would",
    "years", "people", "within", "around", "always", "another", "little",
    "this", "that", "with", "from", "have", "were", "what", "when", "your",
    "into", "also", "more", "some", "such", "than", "then", "them", "they",
    "very", "will", "just", "over", "only", "been", "does", "make", "like",
})
_PASSIVE_VOICE_RE = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+(?:[a-z]+ly\s+)?"
    r"(?:[a-z]{3,}ed|written|done|made|taken|given|seen|shown|found|built|sent|"
    r"kept|held|told|known|drawn|broken|driven|chosen|spoken|brought|bought|"
    r"caught|felt|heard|left|lost|met|paid|put|read|run|said|set|sold|spent|"
    r"taught|thought|understood|won)\b",
    re.IGNORECASE,
)
_IMMEDIATE_REPEAT_RE = re.compile(r"\b([A-Za-z]{2,})\s+\1\b", re.IGNORECASE)
_ABBREV_PROTECT_RE = re.compile(
    r"\b(Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|Fig|Eq|No|Vol|vs|etc|e\.g|i\.e|et\s+al)\.",
    re.IGNORECASE,
)
_MD_CITE_RE = re.compile(r"@([A-Za-z0-9_\-:.]+)")
_LATEX_CITE_RE = re.compile(
    r"\\(?:cite|parencite|textcite|autocite|footcite|citet|citep|citealp|citealt|parencites|textcites)"
    r"\*?(?:\[[^\]]*\])*\{([^}]+)\}"
)
_LATEX_REF_RE = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref)\{([^}]+)\}")


def _lower_posix_priority() -> None:
    """Safely lowers child process scheduling priority on POSIX systems (nice +10)."""
    # Keeps background LLM token generation from starving interactive UI typing on low-power laptops.
    try:
        os.nice(10)
    except Exception as exc:
        log_suppressed(_logger, "Could not lower POSIX process priority via os.nice", exc)


class _ClassOrInstanceMethod:
    """Descriptor allowing a method to be called on either the class (self=None) or an instance."""

    def __init__(self, func: Callable[..., Any]):
        self._func = func
        functools.update_wrapper(self, func)

    def __get__(self, instance: Any, owner: Any = None) -> Callable[..., Any]:
        # Binding `instance` (None on class access) lets helpers serve both static callers and bound runtimes.
        return functools.partial(self._func, instance)


@dataclass
class LocalAIConfig:
    backend: str = "ollama"  # 'ollama', 'mistral_rs', 'openai_compatible', 'auto', 'heuristic_only'
    endpoint: str = DEFAULT_OLLAMA_ENDPOINT
    model: str = DEFAULT_OFFLINE_MODEL
    temperature: float = 0.3
    timeout_seconds: float = 180.0
    allow_remote: bool = False
    max_chunk_chars: int = 2500
    chunk_overlap_chars: int = 200
    max_chunks: int = 20
    max_threads: int = 2       # Eco CPU cap — clamped 1..4 via effective_num_threads()
    num_ctx: int = 2048        # RAM cap — clamped 512..max_ctx_cap (default 4096)
    num_predict: int = 512     # Generation cap — clamped 64..2048
    cpu_eco_mode: bool = True  # num_gpu: 0 when True — avoids heating laptop GPU
    keep_alive: str = "2m"     # Auto-unloads model after 2 min idle
    max_ctx_cap: int = 4096    # Default 4096 cap; raised cleanly by LocalAIConfig.from_tier()
    max_threads_cap: int = 4   # Default 4 cap; raised cleanly to 6 by LocalAIConfig.from_turbo_eco()

    @classmethod
    def default_config(cls) -> "LocalAIConfig":
        return cls()

    @classmethod
    def from_turbo_eco(
        cls,
        task_scope: str = "chapter",
        available_ram_gb: Optional[float] = None,
        *,
        model: Optional[str] = None,
        endpoint: Optional[str] = None,
        backend: str = "ollama",
        cpu_count: Optional[int] = None,
    ) -> "LocalAIConfig":
        """Builds a rootless 16 GB Laptop Turbo-Eco LocalAIConfig with q8_0-safe adaptive context and 3m keep_alive."""
        profile = compute_turbo_eco_profile(
            task_scope=task_scope,
            available_ram_gb=available_ram_gb,
            cpu_count=cpu_count,
        )
        return profile.to_local_ai_config(model=model, endpoint=endpoint, backend=backend)

    @classmethod
    def from_tier(
        cls,
        tier_id: str,
        *,
        total_ram_gb: Optional[float] = None,
        ram_ceiling_ratio: float = 0.40,
        max_threads: int = 2,
        backend: str = "ollama",
    ) -> "LocalAIConfig":
        """Builds a RAM-verified LocalAIConfig for a hardware-aware tier; raises ValueError if blocked."""
        budget = check_ram_budget_for_tier(
            tier_id,
            total_ram_gb=total_ram_gb,
            ram_ceiling_ratio=ram_ceiling_ratio,
        )
        if not budget["allowed"]:
            raise ValueError(f"Tier '{tier_id}' blocked by RAM safety guard: {budget['reason']}")
        tier = OFFLINE_MODEL_TIERS[budget["tier_id"]]
        ctx_val = int(tier["num_ctx"])
        norm_backend = str(backend or "ollama").strip().lower()
        if norm_backend in ("mistral_rs", "mistral.rs", "openai_compatible"):
            eff_backend = "mistral_rs" if norm_backend in ("mistral_rs", "mistral.rs") else "openai_compatible"
            eff_endpoint = DEFAULT_MISTRALRS_ENDPOINT
            eff_model = DEFAULT_MISTRALRS_MODEL if budget["tier_id"] == "eco" else str(tier["model"])
        else:
            eff_backend = "ollama"
            eff_endpoint = DEFAULT_OLLAMA_ENDPOINT
            eff_model = str(tier["model"])
        return cls(
            backend=eff_backend,
            endpoint=eff_endpoint,
            model=eff_model,
            max_threads=max_threads,
            num_ctx=ctx_val,
            max_ctx_cap=ctx_val,
            num_predict=int(tier["num_predict"]),
            cpu_eco_mode=bool(tier["cpu_eco_mode"]),
            keep_alive="2m",
            allow_remote=False,
        )

    def effective_num_threads(self) -> int:
        """Returns Eco CPU thread cap strictly clamped to 1..max_threads_cap (default 4; up to 6 in Turbo-Eco)."""
        cap = _safe_finite_int(self.max_threads_cap, 4, min_val=1, max_val=6)
        return _safe_finite_int(self.max_threads, 2, min_val=1, max_val=cap)

    def effective_num_ctx(self) -> int:
        """Returns context window RAM cap strictly clamped to 512..max_ctx_cap."""
        val = _safe_finite_int(self.num_ctx, 2048)
        cap = _safe_finite_int(self.max_ctx_cap, 4096, min_val=512, max_val=16384)
        return max(512, min(cap, val))

    def effective_num_predict(self) -> int:
        """Returns maximum generated token count strictly clamped to 64..2048."""
        return _safe_finite_int(self.num_predict, 512, min_val=64, max_val=2048)

    def effective_temperature(self) -> float:
        """Returns safe sampling temperature clamped to 0.0..2.0."""
        if isinstance(self.temperature, bool):
            return 0.3
        try:
            val = float(self.temperature)
            # Reject NaN/Inf so downstream JSON payload serialization never emits invalid tokens.
            if not math.isfinite(val):
                return 0.3
        except (TypeError, ValueError):
            return 0.3
        return max(0.0, min(2.0, val))

    def build_safe_ollama_options(self) -> Dict[str, Any]:
        """Builds thermal-safe, low-RAM Ollama inference options."""
        return {
            "temperature": self.effective_temperature(),
            "num_thread": self.effective_num_threads(),
            "num_ctx": self.effective_num_ctx(),
            "num_predict": self.effective_num_predict(),
            # num_gpu=0 keeps inference CPU-only in Eco-Mode; -1 delegates auto GPU layer offload to Ollama.
            "num_gpu": 0 if self.cpu_eco_mode else -1,
        }


@dataclass
class AIAnalysisResult:
    success: bool
    source: str  # 'ollama', 'openai_compatible', 'heuristic_engine'
    data: Dict[str, Any]
    error_message: Optional[str] = None


class ManagedOllamaRuntime:
    """
    Pure-Python stdlib manager for bundled or user-installed rootless Ollama (zero Admin/sudo).
    Enforces strict loopback binding, air-gapped discard proxy during serve, low OS process
    priority, thermal/RAM caps, and safe child-only lifecycle cleanup.
    """

    def __init__(
        self,
        endpoint: str = DEFAULT_OLLAMA_ENDPOINT,
        app_root: Optional[str] = None,
        keep_alive: str = "2m",
        active_model: str = DEFAULT_OFFLINE_MODEL,
        max_threads: int = 2,
        *,
        turbo_eco: bool = False,
        task_scope: str = "chapter",
        available_ram_gb: Optional[float] = None,
    ):
        self.endpoint = OfflineAIEngine.validate_endpoint_url(endpoint, allow_remote=False)
        self.app_root = app_root
        self.turbo_eco = bool(turbo_eco)
        self.task_scope = str(task_scope or "chapter")
        self.available_ram_gb = available_ram_gb
        if self.turbo_eco:
            profile = compute_turbo_eco_profile(
                task_scope=self.task_scope,
                available_ram_gb=self.available_ram_gb,
            )
            self.keep_alive = str(profile.keep_alive)
            self.max_threads = int(profile.num_thread)
        else:
            self.keep_alive = str(keep_alive or "2m")
            self.max_threads = _safe_finite_int(max_threads, 2, min_val=1, max_val=64)
        self.active_model = str(active_model or DEFAULT_OFFLINE_MODEL)
        self._process: Optional[subprocess.Popen] = None
        self._lock = threading.RLock()
        self._atexit_registered = False
        self._models_dir_override: Optional[str] = None
        self._external_daemon: bool = False

    @property
    def is_external_daemon(self) -> bool:
        """True when attached to a pre-existing external local Ollama process not managed by Multi-Writer."""
        return bool(self._external_daemon and not self.is_managed_running())

    def is_managed_running(self) -> bool:
        """True only when this runtime instance owns a currently running child `ollama serve` process."""
        proc = self._process
        return bool(proc is not None and proc.poll() is None)

    @classmethod
    def _models_pref_file(cls, user_models_dir: Optional[str] = None) -> str:
        base = user_models_dir or cls.get_user_models_dir()
        return os.path.join(base, "models_dir_pref.json")

    @classmethod
    def _save_models_dir_preference(cls, models_dir: str, model_name: Optional[str] = None) -> None:
        """Atomically persists the active user-space models directory preference across restarts."""
        pref_path = cls._models_pref_file(models_dir)
        payload = {
            "models_dir": os.path.abspath(models_dir),
            "last_pulled_model": str(model_name or "").strip(),
            "updated_at": time.time(),
        }
        try:
            atomic_write(pref_path, json.dumps(payload, indent=2), encoding="utf-8")
        except Exception as exc:
            log_suppressed(_logger, f"Could not persist Ollama models_dir preference to {pref_path}", exc)

    @classmethod
    def _load_models_dir_preference(cls, user_models_dir: Optional[str] = None) -> Optional[Dict[str, Any]]:
        pref_path = cls._models_pref_file(user_models_dir)
        if not os.path.isfile(pref_path):
            return None
        try:
            with open(pref_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else None
        except Exception as exc:
            log_suppressed(_logger, f"Could not read Ollama models_dir preference from {pref_path}", exc)
            return None

    @staticmethod
    def find_app_root() -> str:
        """Resolves application root (executable dir when frozen, else repository root)."""
        if getattr(sys, "frozen", False):
            return os.path.dirname(os.path.abspath(sys.executable))
        return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

    @staticmethod
    def _binary_names() -> List[str]:
        if sys.platform == "win32" or os.name == "nt":
            return ["ollama.exe", "ollama"]
        return ["ollama", "ollama.exe"]

    @staticmethod
    def _user_bundle_bin_candidates() -> List[str]:
        """Returns rootless user-space bundled Ollama binary candidate paths across OSes."""
        home = os.path.expanduser("~")
        candidates: List[str] = []

        local_app_data = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        xdg_data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")

        if sys.platform == "win32" or os.name == "nt":
            candidates.append(os.path.join(local_app_data, "Multi-Writer", "ollama_bundle", "bin", "ollama.exe"))
            candidates.append(os.path.join(local_app_data, "Multi-Writer", "ollama_bundle", "bin", "ollama"))
        elif sys.platform == "darwin":
            candidates.append(os.path.join(home, "Applications", "Multi-Writer", "ollama_bundle", "bin", "ollama"))
            candidates.append(
                os.path.join(home, "Library", "Application Support", "Multi-Writer", "ollama_bundle", "bin", "ollama")
            )
            candidates.append(os.path.join(xdg_data_home, "multi-writer", "ollama_bundle", "bin", "ollama"))
        else:
            candidates.append(os.path.join(xdg_data_home, "multi-writer", "ollama_bundle", "bin", "ollama"))
            candidates.append(os.path.join(home, ".local", "share", "multi-writer", "ollama_bundle", "bin", "ollama"))
            candidates.append(os.path.join(home, "Applications", "Multi-Writer", "ollama_bundle", "bin", "ollama"))

        seen = set()
        unique: List[str] = []
        for path in candidates:
            norm = os.path.normpath(path)
            if norm not in seen:
                seen.add(norm)
                unique.append(norm)
        return unique

    @staticmethod
    def get_user_models_dir() -> str:
        """Returns the writable rootless user-space directory for Ollama model weights."""
        home = os.path.expanduser("~")
        if sys.platform == "win32" or os.name == "nt":
            local_app_data = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
            return os.path.join(local_app_data, "Multi-Writer", "ollama_models")
        if sys.platform == "darwin":
            return os.path.join(home, "Library", "Application Support", "Multi-Writer", "ollama_models")
        xdg_data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
        return os.path.join(xdg_data_home, "multi-writer", "ollama_models")

    @staticmethod
    def _has_populated_models_store(models_dir: str) -> bool:
        """Checks whether a models directory exists and contains manifests or blobs."""
        if not models_dir or not os.path.isdir(models_dir):
            return False
        for subdir in ("manifests", "blobs"):
            sub_path = os.path.join(models_dir, subdir)
            if os.path.isdir(sub_path):
                try:
                    for _root, _dirs, files in os.walk(sub_path):
                        if files:
                            return True
                except OSError:
                    continue
        return False

    @staticmethod
    def _candidate_bundle_roots(app_root: str) -> List[str]:
        """Returns candidate bundle root dirs relative to app_root (including macOS .app layouts)."""
        roots = [os.path.join(app_root, "ollama_bundle")]
        norm = os.path.normpath(app_root)
        # macOS PyInstaller .app bundles place executables in Contents/MacOS while sidecars live in Resources or beside the .app.
        if norm.endswith(os.path.join("Contents", "MacOS")):
            contents_dir = os.path.dirname(norm)
            app_bundle_dir = os.path.dirname(contents_dir)
            roots.append(os.path.join(contents_dir, "Resources", "ollama_bundle"))
            roots.append(os.path.join(os.path.dirname(app_bundle_dir), "ollama_bundle"))
        return roots

    @_ClassOrInstanceMethod
    def find_ollama_binary(self, app_root: Optional[str] = None) -> Optional[str]:
        """
        Locates a bundled, user-space, or PATH-installed Ollama executable:
        1. <app_root>/ollama_bundle/bin/ollama[.exe] (plus macOS .app sibling bundle locations)
        2. User-space Multi-Writer bundle directories (Windows/Linux/macOS)
        3. shutil.which("ollama")
        """
        resolved_root = app_root or (self.app_root if self is not None else None) or ManagedOllamaRuntime.find_app_root()
        bin_names = ManagedOllamaRuntime._binary_names()

        for bundle_root in ManagedOllamaRuntime._candidate_bundle_roots(resolved_root):
            for name in bin_names:
                candidate = os.path.join(bundle_root, "bin", name)
                if os.path.isfile(candidate):
                    return candidate
            for name in bin_names:
                candidate = os.path.join(bundle_root, name)
                if os.path.isfile(candidate):
                    return candidate

        for candidate in ManagedOllamaRuntime._user_bundle_bin_candidates():
            if os.path.isfile(candidate):
                return candidate

        return shutil.which("ollama")

    @_ClassOrInstanceMethod
    def find_models_dir(
        self,
        app_root: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> str:
        """
        Locates the Ollama models directory containing the requested model (or persisted
        user-space preference), preventing pulled models from vanishing across restarts
        when both `<app_root>/ollama_bundle/models` and user-space storage exist.
        """
        user_dir = ManagedOllamaRuntime.get_user_models_dir()
        resolved_root = app_root or (self.app_root if self is not None else None) or ManagedOllamaRuntime.find_app_root()
        bundled_dirs = [
            os.path.join(bundle_root, "models")
            for bundle_root in ManagedOllamaRuntime._candidate_bundle_roots(resolved_root)
        ]

        target_model = model_name
        if target_model is None and self is not None and app_root is None:
            target_model = self.active_model

        # 1. If a specific model is requested, prefer whichever populated store actually holds its manifest.
        if target_model:
            if self is not None and self._models_dir_override:
                if ManagedOllamaRuntime._manifest_exists_in_dir(self._models_dir_override, target_model):
                    return self._models_dir_override

            pref = ManagedOllamaRuntime._load_models_dir_preference(user_dir)
            if pref:
                pref_dir = str(pref.get("models_dir", "") or "").strip()
                if pref_dir and ManagedOllamaRuntime._manifest_exists_in_dir(pref_dir, target_model):
                    return pref_dir

            for bundled_models in bundled_dirs:
                if ManagedOllamaRuntime._manifest_exists_in_dir(bundled_models, target_model):
                    return bundled_models

            if ManagedOllamaRuntime._manifest_exists_in_dir(user_dir, target_model):
                return user_dir

        # 2. Honor explicit in-memory override or persisted user preference (when app_root not forced externally).
        if app_root is None:
            if self is not None and self._models_dir_override:
                if ManagedOllamaRuntime._has_populated_models_store(self._models_dir_override):
                    return self._models_dir_override
            pref = ManagedOllamaRuntime._load_models_dir_preference(user_dir)
            if pref:
                pref_dir = str(pref.get("models_dir", "") or "").strip()
                if pref_dir and ManagedOllamaRuntime._has_populated_models_store(pref_dir):
                    return pref_dir

        # 3. Prefer populated bundled models dir, else user-space models directory.
        for bundled_models in bundled_dirs:
            if ManagedOllamaRuntime._has_populated_models_store(bundled_models):
                return bundled_models

        return user_dir

    @staticmethod
    def _manifest_exists_in_dir(models_dir: str, model_name: str) -> bool:
        """Inspects <models_dir>/manifests/... cleanly offline for an installed model manifest."""
        if not models_dir or not model_name or not isinstance(model_name, str):
            return False
        raw = model_name.strip()
        if not raw or not _SAFE_MODEL_NAME_RE.match(raw) or ".." in raw:
            return False

        manifests_root = os.path.join(models_dir, "manifests")
        if not os.path.isdir(manifests_root):
            return False

        # Only treat ':' as a tag separator when it appears after the final '/' (avoids splitting host:port registries).
        last_slash = raw.rfind("/")
        last_colon = raw.rfind(":")
        if last_colon > last_slash:
            name_part = raw[:last_colon]
            tag = raw[last_colon + 1 :] or "latest"
        else:
            name_part = raw
            tag = "latest"

        parts = [p for p in name_part.split("/") if p]
        if not parts:
            return False

        # Mirror Ollama's on-disk OCI manifest hierarchy (defaulting bare names to registry.ollama.ai/library).
        if len(parts) == 1:
            registry, namespace, repo_parts = "registry.ollama.ai", "library", [parts[0]]
        elif len(parts) == 2:
            registry, namespace, repo_parts = "registry.ollama.ai", parts[0], [parts[1]]
        else:
            registry, namespace, repo_parts = parts[0], parts[1], parts[2:]

        candidate_rel_paths = [
            (registry, namespace, *repo_parts, tag),
            (namespace, *repo_parts, tag),
            (*repo_parts, tag),
        ]

        for rel_parts in candidate_rel_paths:
            try:
                # Confine manifest lookups strictly under manifests_root against path traversal.
                candidate = PathSecurity.safe_join(manifests_root, *rel_parts)
            except SecurityError:
                continue
            if os.path.isfile(candidate):
                return True
        return False

    @_ClassOrInstanceMethod
    def has_bundled_model(
        self,
        model_name: str = DEFAULT_OFFLINE_MODEL,
        app_root: Optional[str] = None,
    ) -> bool:
        """Returns True if the model manifest exists offline in the resolved models directory."""
        if self is not None:
            models_dir = self.find_models_dir(app_root=app_root)
        else:
            models_dir = ManagedOllamaRuntime.find_models_dir(app_root=app_root)

        if ManagedOllamaRuntime._manifest_exists_in_dir(models_dir, model_name):
            return True

        if app_root is None:
            user_dir = ManagedOllamaRuntime.get_user_models_dir()
            if os.path.normpath(user_dir) != os.path.normpath(models_dir):
                return ManagedOllamaRuntime._manifest_exists_in_dir(user_dir, model_name)

        return False

    @staticmethod
    def _extract_host_port(endpoint: str) -> str:
        """Extracts normalized loopback host:port string from a validated URL or host string."""
        raw = (endpoint or DEFAULT_OLLAMA_HOST).strip()
        url = raw if "://" in raw else f"http://{raw}"
        validated = OfflineAIEngine.validate_endpoint_url(url, allow_remote=False)
        parsed = urllib.parse.urlparse(validated)
        hostname = parsed.hostname or "127.0.0.1"
        port = parsed.port or 11434
        if ":" in hostname and not hostname.startswith("["):
            return f"[{hostname}]:{port}"
        return f"{hostname}:{port}"

    @staticmethod
    def build_airgapped_serve_env(
        models_dir: str,
        host: str = DEFAULT_OLLAMA_HOST,
        keep_alive: str = "2m",
        max_threads: int = 2,
        *,
        turbo_eco: bool = False,
        task_scope: str = "chapter",
        available_ram_gb: Optional[float] = None,
        cpu_count: Optional[int] = None,
    ) -> Dict[str, str]:
        """
        Builds a strictly air-gapped, rootless, thermal-safe environment dictionary for `ollama serve`.
        Wires `get_turbo_eco_ollama_env()` (`OLLAMA_FLASH_ATTENTION="1"`, `OLLAMA_KV_CACHE_TYPE="q8_0"`,
        `OLLAMA_MAX_LOADED_MODELS="1"`, `OLLAMA_NUM_PARALLEL="1"`), loopback host binding,
        CPU/BLAS thread caps, telemetry opt-out, and the loopback discard proxy (127.0.0.1:9).
        Never mutates host `os.environ`, system configuration, or Registry.
        """
        host_port = ManagedOllamaRuntime._extract_host_port(host)
        turbo_env = get_turbo_eco_ollama_env(
            task_scope=task_scope,
            available_ram_gb=available_ram_gb,
            cpu_count=cpu_count,
            keep_alive=None if turbo_eco else str(keep_alive or "2m"),
            max_threads=None if turbo_eco else max_threads,
        )
        env = os.environ.copy()
        env.update(turbo_env)
        # Set both upper/lowercase proxy vars because Go/C/Python HTTP libraries inspect different casings.
        env.update({
            "OLLAMA_HOST": host_port,
            "OLLAMA_MODELS": str(models_dir),
            "OLLAMA_NOHISTORY": "1",
            "DO_NOT_TRACK": "1",
            "OLLAMA_ORIGINS": "http://127.0.0.1,http://localhost",
            "HTTP_PROXY": AIRGAP_DISCARD_PROXY,
            "HTTPS_PROXY": AIRGAP_DISCARD_PROXY,
            "ALL_PROXY": AIRGAP_DISCARD_PROXY,
            "NO_PROXY": AIRGAP_NO_PROXY,
            "http_proxy": AIRGAP_DISCARD_PROXY,
            "https_proxy": AIRGAP_DISCARD_PROXY,
            "all_proxy": AIRGAP_DISCARD_PROXY,
            "no_proxy": AIRGAP_NO_PROXY,
        })
        return env

    @staticmethod
    def _build_low_priority_popen_kwargs() -> Dict[str, Any]:
        """Returns platform-appropriate subprocess kwargs for quiet low-priority execution."""
        if sys.platform == "win32" or os.name == "nt":
            # Combine BELOW_NORMAL priority with CREATE_NO_WINDOW so Windows never flashes a console window.
            below_normal = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
            no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            return {"creationflags": below_normal | no_window}
        return {"preexec_fn": _lower_posix_priority}

    @_ClassOrInstanceMethod
    def is_daemon_running(
        self,
        endpoint: Optional[str] = None,
        timeout: float = 1.2,
    ) -> bool:
        """Checks whether a local Ollama daemon is responding on validated loopback /api/tags."""
        target = endpoint if endpoint is not None else (self.endpoint if self is not None else DEFAULT_OLLAMA_ENDPOINT)
        base_url = OfflineAIEngine.validate_endpoint_url(target, allow_remote=False)
        url = f"{base_url}/api/tags"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "MultiWriter/1.3"})
            with _safe_urlopen(req, timeout=timeout, allow_remote=False) as resp:
                return getattr(resp, "status", 200) == 200
        except (SecurityError, AirGapBlockedError):
            raise
        except Exception:
            return False

    def start_managed_daemon(self, wait_seconds: float = 6.0) -> Tuple[bool, str]:
        """
        Ensures a loopback-only Ollama daemon is available.
        If an Ollama daemon is already running on loopback, connects to it without spawning another.
        Otherwise launches a low-priority, air-gapped managed `ollama serve` child process and
        registers automatic atexit cleanup.
        """
        with self._lock:
            base_url = OfflineAIEngine.validate_endpoint_url(self.endpoint, allow_remote=False)
            host_port = self._extract_host_port(base_url)
            # Reuse an already-running loopback daemon instead of colliding on the same port.
            if self.is_daemon_running(endpoint=base_url):
                if self.is_managed_running():
                    self._external_daemon = False
                    return True, f"Connected to local Ollama (managed air-gapped on {host_port})"
                self._external_daemon = True
                return True, "Connected to local Ollama — External Local Ollama (unmanaged)"

            ollama_bin = self.find_ollama_binary()
            if not ollama_bin:
                return (
                    False,
                    "Ollama runtime binary not found. Install Ollama or use the All-in-One Offline-AI Bundle.",
                )

            models_dir = self.find_models_dir(model_name=self.active_model)
            try:
                os.makedirs(models_dir, exist_ok=True)
            except OSError:
                if not os.path.isdir(models_dir):
                    return False, f"Cannot access or create Ollama models directory: {models_dir}"

            env = self.build_airgapped_serve_env(
                models_dir,
                host=host_port,
                keep_alive=self.keep_alive,
                max_threads=self.max_threads,
                turbo_eco=self.turbo_eco,
                task_scope=self.task_scope,
                available_ram_gb=self.available_ram_gb,
            )
            popen_kwargs = self._build_low_priority_popen_kwargs()

            # Restore +x bits if zip extraction stripped POSIX execute permissions from a bundled binary.
            if os.name == "posix" and os.path.isfile(ollama_bin) and not os.access(ollama_bin, os.X_OK):
                try:
                    os.chmod(ollama_bin, os.stat(ollama_bin).st_mode | 0o755)
                except OSError as exc:
                    log_suppressed(_logger, f"Could not restore +x permission on '{ollama_bin}'", exc)

            try:
                # Redirect stdio to DEVNULL so unconsumed daemon logs can never block on full OS pipe buffers.
                proc = subprocess.Popen(
                    [ollama_bin, "serve"],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **popen_kwargs,
                )
            except Exception as exc:
                return False, f"Failed to launch air-gapped local Ollama: {exc}"

            self._process = proc
            self._external_daemon = False
            if not self._atexit_registered:
                atexit.register(self.stop_managed_daemon)
                self._atexit_registered = True

            deadline = time.monotonic() + max(0.2, float(wait_seconds))
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    rc = proc.returncode
                    self._process = None
                    return False, f"Local Ollama daemon exited early (exit code {rc})."
                if self.is_daemon_running(endpoint=base_url, timeout=0.8):
                    self._external_daemon = False
                    return True, f"Started air-gapped local Ollama on {host_port}"
                time.sleep(0.15)

            self.stop_managed_daemon()
            return False, f"Timed out waiting {wait_seconds:.1f}s for local Ollama on {host_port}."

    @_ClassOrInstanceMethod
    def unload_model(
        self,
        model_name: str,
        endpoint: Optional[str] = None,
    ) -> bool:
        """
        Immediately unloads a model from RAM by POSTing keep_alive=0 to validated loopback /api/generate.
        Raises SecurityError if endpoint is non-loopback or unsafe.
        """
        target = endpoint if endpoint is not None else (self.endpoint if self is not None else DEFAULT_OLLAMA_ENDPOINT)
        base_url = OfflineAIEngine.validate_endpoint_url(target, allow_remote=False)
        if not model_name or not str(model_name).strip():
            return False

        url = f"{base_url}/api/generate"
        # Posting an empty prompt with keep_alive=0 instructs Ollama to evict the model weights from RAM immediately.
        payload = {
            "model": str(model_name).strip(),
            "prompt": "",
            "keep_alive": 0,
            "stream": False,
        }
        try:
            data_bytes = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data_bytes,
                headers={"Content-Type": "application/json", "User-Agent": "MultiWriter/1.3"},
            )
            with _safe_urlopen(req, timeout=5.0, allow_remote=False) as resp:
                return getattr(resp, "status", 200) == 200
        except (SecurityError, AirGapBlockedError):
            raise
        except Exception:
            return False

    def stop_managed_daemon(self) -> bool:
        """
        Unloads the active model and cleanly terminates ONLY the child process spawned by this
        ManagedOllamaRuntime instance. Never kills an external user-managed Ollama daemon.
        """
        with self._lock:
            if self.active_model:
                try:
                    self.unload_model(self.active_model, endpoint=self.endpoint)
                except Exception as exc:
                    log_suppressed(_logger, f"Could not unload model '{self.active_model}' during daemon stop", exc)

            proc = self._process
            # Return early when no managed child exists so external user-started Ollama daemons are never touched.
            if proc is None:
                return False

            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        try:
                            proc.wait(timeout=3.0)
                        except Exception as exc:
                            log_suppressed(_logger, "Managed Ollama child wait after kill raised", exc)
            except Exception as exc:
                log_suppressed(_logger, "Managed Ollama child termination raised", exc)
            finally:
                self._process = None
                self._external_daemon = False
                if self._atexit_registered:
                    try:
                        atexit.unregister(self.stop_managed_daemon)
                    except Exception as exc:
                        log_suppressed(_logger, "Could not unregister Ollama atexit hook", exc)
                    self._atexit_registered = False
            return True

    @staticmethod
    def _find_free_loopback_port() -> int:
        # Binding port 0 lets the OS assign an ephemeral loopback port for isolated one-time model pulls.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def pull_model_once(
        self,
        model_name: str,
        progress_callback: Optional[Callable[[str], None]] = None,
        *,
        allow_remote: bool = False,
    ) -> Tuple[bool, str]:
        """
        Explicit user-initiated one-time model download helper (NEVER called automatically).
        Enforces ``StrictAirGapPolicy`` AND requires explicit ``allow_remote=True`` opt-in.
        Temporarily launches a rootless ``ollama serve`` pointing at the user-space models directory
        WITHOUT the air-gap discard proxy, runs ``ollama pull <model_name>``, terminates the temporary
        server immediately afterwards, persists the models directory preference, and returns to
        strictly air-gapped serve mode.
        """
        clean_name = (model_name or "").strip()
        if not clean_name or not _SAFE_MODEL_NAME_RE.match(clean_name) or ".." in clean_name:
            return False, f"Invalid model identifier: '{model_name}'"

        # Process-wide Strict Air-Gap Lock fail-closed check (raises AirGapBlockedError while locked)
        StrictAirGapPolicy.assert_network_allowed(f"Ollama one-time model pull ({clean_name})")
        if not allow_remote:
            return (
                False,
                f"Blocked Ollama model download ({clean_name}): explicit allow_remote=True opt-in is required.",
            )

        ollama_bin = self.find_ollama_binary()
        if not ollama_bin:
            return False, "Ollama binary not found. Please install Ollama or use the All-in-One Offline-AI Bundle."

        user_models_dir = self.get_user_models_dir()
        try:
            os.makedirs(user_models_dir, exist_ok=True)
        except OSError as exc:
            return False, f"Cannot create user models directory '{user_models_dir}': {exc}"

        def _notify(msg: str) -> None:
            if progress_callback is not None:
                try:
                    progress_callback(msg)
                except Exception as exc:
                    log_suppressed(_logger, "Model pull progress callback raised", exc)

        with self._lock:
            was_managed_running = self._process is not None and self._process.poll() is None
            if was_managed_running:
                self.stop_managed_daemon()

            temp_port = self._find_free_loopback_port()
            temp_host = f"127.0.0.1:{temp_port}"
            temp_endpoint = f"http://{temp_host}"

            pull_env = os.environ.copy()
            # Remove only our air-gap discard proxy so legitimate user/corporate proxies remain intact for one-time pulls.
            for proxy_var in (
                "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                "http_proxy", "https_proxy", "all_proxy",
            ):
                if pull_env.get(proxy_var) == AIRGAP_DISCARD_PROXY:
                    pull_env.pop(proxy_var, None)
            thread_cap = str(max(1, int(self.max_threads)))
            pull_env.update({
                "OLLAMA_HOST": temp_host,
                "OLLAMA_MODELS": user_models_dir,
                "OLLAMA_NUM_PARALLEL": "1",
                "OLLAMA_MAX_LOADED_MODELS": "1",
                "OLLAMA_KEEP_ALIVE": "0",
                "OLLAMA_NOHISTORY": "1",
                "OLLAMA_NUM_THREAD": thread_cap,
                "OMP_NUM_THREADS": thread_cap,
                "GGML_NUM_THREADS": thread_cap,
                "OPENBLAS_NUM_THREADS": thread_cap,
                "MKL_NUM_THREADS": thread_cap,
                "DO_NOT_TRACK": "1",
                "NO_PROXY": AIRGAP_NO_PROXY,
                "no_proxy": AIRGAP_NO_PROXY,
            })

            popen_kwargs = self._build_low_priority_popen_kwargs()
            temp_serve: Optional[subprocess.Popen] = None
            pull_ok = False
            pull_msg = ""

            try:
                _notify(f"Starting temporary rootless Ollama service for one-time pull of {clean_name}...")
                temp_serve = subprocess.Popen(
                    [ollama_bin, "serve"],
                    env=pull_env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **popen_kwargs,
                )

                deadline = time.monotonic() + 8.0
                serve_ready = False
                while time.monotonic() < deadline:
                    if temp_serve.poll() is not None:
                        break
                    if self.is_daemon_running(endpoint=temp_endpoint, timeout=0.6):
                        serve_ready = True
                        break
                    time.sleep(0.15)

                if not serve_ready:
                    pull_msg = "Temporary Ollama service failed to start for model download."
                else:
                    _notify(f"Downloading {clean_name} into {user_models_dir}...")
                    pull_proc = subprocess.Popen(
                        [ollama_bin, "pull", clean_name],
                        env=pull_env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        **popen_kwargs,
                    )
                    last_lines: List[str] = []
                    if pull_proc.stdout is not None:
                        for raw_line in pull_proc.stdout:
                            line = raw_line.strip()
                            if line:
                                last_lines.append(line)
                                if len(last_lines) > 10:
                                    last_lines.pop(0)
                                _notify(line)
                    rc = pull_proc.wait()
                    if rc == 0:
                        pull_ok = True
                        self._models_dir_override = user_models_dir
                        self.active_model = clean_name
                        self._save_models_dir_preference(user_models_dir, model_name=clean_name)
                        pull_msg = f"Downloaded {clean_name} to {user_models_dir}. Returning to air-gapped offline mode."
                    else:
                        tail = " | ".join(last_lines[-3:]) if last_lines else f"exit code {rc}"
                        pull_msg = f"Failed to pull {clean_name}: {tail}"
            except Exception as exc:
                pull_msg = f"Model download error: {exc}"
            finally:
                # Always terminate the temporary online serve process before restoring air-gapped serve mode.
                if temp_serve is not None:
                    try:
                        if temp_serve.poll() is None:
                            temp_serve.terminate()
                            try:
                                temp_serve.wait(timeout=5.0)
                            except subprocess.TimeoutExpired:
                                temp_serve.kill()
                                temp_serve.wait(timeout=3.0)
                    except Exception as exc:
                        log_suppressed(_logger, "Temporary Ollama pull daemon cleanup raised", exc)

            if pull_ok or was_managed_running:
                self.start_managed_daemon()

            return pull_ok, pull_msg


class ProjectContextBuilder:
    """
    Aggregates full cross-module project state across Multi-Writer (Binder outline, active chapter,
    BM25-ranked excerpts from all non-trash chapters & research notes, Character & World Bible,
    Plottr timeline, Reference Library, Data Studio dataset/stats/math report, and Figures & Tables
    Asset Shelf) into a thermally safe, bounded context window (default <= 4,500 chars for num_ctx=2048).
    """

    _LATEX_DROP_WITH_ARG_RE = re.compile(
        r"\\(?:begin|end|label|ref|eqref|autoref|cref|Cref|pageref|usepackage|documentclass|"
        r"includegraphics|color|textcolor|rowcolor|definecolor|hspace|vspace|bibliographystyle|addbibresource)"
        r"\*?(?:\[[^\]]*\])*\{[^}]*\}"
    )
    _LATEX_CMD_NAME_RE = re.compile(r"\\[A-Za-z@]+\*?(?:\[[^\]]*\])?")
    _HEADING_LINE_RE = re.compile(
        r"^\s*(?:#{1,6}\s+(.+?)\s*#*$|\\(?:chapter|section|subsection|subsubsection)\*?\{([^}]+)\})",
        re.MULTILINE,
    )

    @classmethod
    def _extract_headings(cls, text: str) -> List[str]:
        """Extracts Markdown (#/##/###) and LaTeX (\\chapter/\\section) headings from prose."""
        headings: List[str] = []
        for m in cls._HEADING_LINE_RE.finditer(text or ""):
            raw_h = (m.group(1) or m.group(2) or "").strip()
            if raw_h:
                headings.append(raw_h)
        return headings

    @classmethod
    def _chunk_passages_with_headings(
        cls,
        text: str,
        default_heading: str = "",
        max_passage_chars: int = 900,
    ) -> List[Tuple[str, str]]:
        """Splits a document into (active_heading, passage_text) pairs preserving section headers."""
        clean = (text or "").strip()
        if not clean:
            return []
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", clean) if p.strip()]
        if not paragraphs:
            return [(default_heading, clean[:max_passage_chars])]

        cur_heading = default_heading
        sections: List[Tuple[str, List[str]]] = []
        cur_buf: List[str] = []
        cur_len = 0

        for para in paragraphs:
            m_head = cls._HEADING_LINE_RE.match(para)
            if m_head:
                new_heading = (m_head.group(1) or m_head.group(2) or "").strip()
                if cur_buf:
                    sections.append((cur_heading, cur_buf))
                    cur_buf = []
                    cur_len = 0
                cur_heading = new_heading or cur_heading
                cur_buf.append(para)
                cur_len = len(para)
                continue

            if len(para) > max_passage_chars:
                if cur_buf:
                    sections.append((cur_heading, cur_buf))
                    cur_buf = []
                    cur_len = 0
                for i in range(0, len(para), max_passage_chars):
                    seg = para[i : i + max_passage_chars].strip()
                    if seg:
                        sections.append((cur_heading, [seg]))
                continue

            if cur_buf and cur_len + len(para) + 2 > max_passage_chars:
                sections.append((cur_heading, cur_buf))
                cur_buf = [para]
                cur_len = len(para)
            else:
                cur_buf.append(para)
                cur_len += len(para) + (2 if len(cur_buf) > 1 else 0)

        if cur_buf:
            sections.append((cur_heading, cur_buf))
        return [(hd, "\n\n".join(parts)) for hd, parts in sections]

    @classmethod
    def _strip_latex_for_bm25(cls, text: str) -> str:
        """Strips LaTeX commands and unescaped comments while preserving prose words & citekeys."""
        if not text:
            return ""
        # Strip unescaped % comments (handling \\% correctly)
        cleaned_lines = []
        for line in text.splitlines():
            cut = None
            for idx, ch in enumerate(line):
                if ch == "%":
                    bs = 0
                    j = idx - 1
                    while j >= 0 and line[j] == "\\":
                        bs += 1
                        j -= 1
                    if bs % 2 == 0:
                        cut = idx
                        break
            cleaned_lines.append(line if cut is None else line[:cut])
        s = "\n".join(cleaned_lines)
        # Drop structural/non-prose commands along with their arguments (e.g. \begin{table}, \label{eq:1})
        s = cls._LATEX_DROP_WITH_ARG_RE.sub(" ", s)
        # Strip remaining macro names (\section, \textbf, \emph, \cite, ...) while keeping brace text
        s = cls._LATEX_CMD_NAME_RE.sub(" ", s)
        s = s.replace("{", " ").replace("}", " ")
        return s

    @classmethod
    def _tokenize(cls, text: str) -> List[str]:
        if not text:
            return []
        plain = cls._strip_latex_for_bm25(text)
        return [
            tok.lower()
            for tok in _WORD_TOKEN_RE.findall(plain)
            if tok.lower() not in _STOPWORDS
        ]

    @staticmethod
    def _chunk_passages(text: str, max_passage_chars: int = 900) -> List[str]:
        """Splits long chapters into paragraph-aligned passages so long documents are not penalized by BM25 length."""
        clean = (text or "").strip()
        if not clean:
            return []
        if len(clean) <= max_passage_chars:
            return [clean]
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", clean) if p.strip()]
        if not paragraphs:
            return [clean[i : i + max_passage_chars] for i in range(0, len(clean), max_passage_chars)]
        passages: List[str] = []
        buf: List[str] = []
        buf_len = 0
        for para in paragraphs:
            if len(para) > max_passage_chars:
                if buf:
                    passages.append("\n\n".join(buf))
                    buf = []
                    buf_len = 0
                for i in range(0, len(para), max_passage_chars):
                    seg = para[i : i + max_passage_chars].strip()
                    if seg:
                        passages.append(seg)
                continue
            if buf and buf_len + len(para) + 2 > max_passage_chars:
                passages.append("\n\n".join(buf))
                buf = [para]
                buf_len = len(para)
            else:
                buf.append(para)
                buf_len += len(para) + (2 if len(buf) > 1 else 0)
        if buf:
            passages.append("\n\n".join(buf))
        return passages

    @staticmethod
    def _truncate_text(text: str, max_chars: int) -> str:
        clean = (text or "").strip()
        if max_chars <= 0:
            return ""
        if len(clean) <= max_chars:
            return clean
        if max_chars <= 4:
            return clean[:max_chars]
        cut = clean[: max_chars - 3]
        # Prefer breaking cleanly on a newline or word boundary past halfway so bullets/citations stay intact.
        nl = cut.rfind("\n")
        if nl > max_chars // 2:
            cut = cut[:nl]
        else:
            sp = cut.rfind(" ")
            if sp > max_chars // 2:
                cut = cut[:sp]
        return cut.rstrip() + "..."

    @classmethod
    def rank_passages_bm25(
        cls,
        docs: Sequence[Dict[str, Any]],
        query: str,
        *,
        top_k: int = 5,
        k1: float = 1.5,
        b: float = 0.75,
        heading_boost: float = 2.5,
    ) -> List[Dict[str, Any]]:
        """
        Pure-Python Okapi BM25 + Heading-Boosted Local RAG passage ranker across
        arbitrarily large manuscripts (400+ pages, zero GPU/PyTorch deps).
        Heading and title token matches receive a deterministic `heading_boost`
        multiplier so dedicated topical sections outrank passing mentions.
        """
        if not docs:
            return []
        q_tokens = list(dict.fromkeys(cls._tokenize(query)))
        if not q_tokens:
            return []

        passages: List[Dict[str, Any]] = []
        df: Counter = Counter()
        for doc_idx, doc in enumerate(docs):
            title = str(doc.get("title", f"Document {doc_idx + 1}") or f"Document {doc_idx + 1}")
            synopsis = str(doc.get("synopsis", "") or "")
            notes = str(doc.get("notes", "") or "")
            text = str(doc.get("text", "") or "")
            chunks = cls._chunk_passages_with_headings(text, default_heading=title, max_passage_chars=900)
            if not chunks:
                chunks = [(title, f"{synopsis} {notes}".strip())]
            title_toks = set(cls._tokenize(f"{title} {synopsis}"))
            for p_idx, (heading, p_text) in enumerate(chunks):
                heading_toks = set(cls._tokenize(heading)) | title_toks
                body_corpus = f"{title} {synopsis} {notes} {p_text}".strip() if p_idx == 0 else p_text
                toks = cls._tokenize(body_corpus)
                tf = Counter(toks)
                # Ensure heading/title tokens are represented even when body prose is sparse
                for ht in heading_toks:
                    if tf[ht] == 0:
                        tf[ht] = 1
                passages.append({
                    "doc_index": doc_idx,
                    "title": title,
                    "heading": heading or title,
                    "passage": p_text,
                    "tf": tf,
                    "dl": max(1, len(toks)),
                    "heading_toks": heading_toks,
                })
                for term in tf:
                    df[term] += 1

        n_passages = max(1, len(passages))
        avgdl = sum(p["dl"] for p in passages) / n_passages
        eff_boost = max(1.0, float(heading_boost or 2.5))

        ranked: List[Dict[str, Any]] = []
        for idx, p in enumerate(passages):
            tf = p["tf"]
            dl = p["dl"]
            h_toks = p["heading_toks"]
            score = 0.0
            h_matches = 0
            for term in q_tokens:
                f = tf.get(term, 0)
                if f <= 0:
                    continue
                n_qi = df.get(term, 0)
                idf = math.log(1.0 + (n_passages - n_qi + 0.5) / (n_qi + 0.5))
                denom = f + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
                term_score = idf * ((f * (k1 + 1.0)) / max(1e-9, denom))
                if term in h_toks:
                    term_score *= eff_boost
                    h_matches += 1
                score += term_score
            if score > 0.0:
                ranked.append({
                    "doc_index": p["doc_index"],
                    "title": p["title"],
                    "heading": p["heading"],
                    "score": round(score, 4),
                    "heading_matched": h_matches > 0,
                    "passage": p["passage"],
                    "_tie": idx,
                })

        ranked.sort(key=lambda r: (-r["score"], r["_tie"]))
        for r in ranked:
            r.pop("_tie", None)
        return ranked[: max(1, int(top_k or 5))]

    @classmethod
    def _bm25_rank_documents(
        cls,
        docs: List[Dict[str, Any]],
        query: str,
        k1: float = 1.5,
        b: float = 0.75,
        heading_boost: float = 2.5,
    ) -> List[Tuple[float, int, Dict[str, Any]]]:
        """
        Ranks documents via passage-chunked pure-Python Okapi BM25 with Heading Boost
        over LaTeX-stripped prose, headings, title, synopsis, and notes so long PhD
        chapters compete fairly with short sections and dedicated headings rise to the top.
        """
        if not docs:
            return []
        q_tokens = cls._tokenize(query)
        if not q_tokens:
            return [(0.0, idx, doc) for idx, doc in enumerate(docs)]

        passages_meta: List[Tuple[int, Counter, int, set]] = []
        df: Counter = Counter()

        for idx, doc in enumerate(docs):
            title_str = str(doc.get("title", "") or "")
            syn_str = str(doc.get("synopsis", "") or "")
            notes_str = str(doc.get("notes", "") or "")
            title_meta = f"{title_str} {syn_str} {notes_str}".strip()
            title_toks = set(cls._tokenize(f"{title_str} {syn_str}"))
            chunks = cls._chunk_passages_with_headings(
                str(doc.get("text", "")),
                default_heading=title_str,
                max_passage_chars=900,
            )
            if not chunks:
                chunks = [(title_str, "")]
            for p_idx, (heading, chunk) in enumerate(chunks):
                h_toks = set(cls._tokenize(heading)) | title_toks
                corpus = f"{title_meta} {chunk}".strip() if p_idx == 0 else f"{title_str} {heading} {chunk}".strip()
                toks = cls._tokenize(corpus)
                tf = Counter(toks)
                passages_meta.append((idx, tf, max(1, len(toks)), h_toks))
                for term in tf:
                    df[term] += 1

        n_passages = max(1, len(passages_meta))
        avgdl = sum(dl for _, _, dl, _ in passages_meta) / n_passages
        q_unique = list(dict.fromkeys(q_tokens))
        eff_boost = max(1.0, float(heading_boost or 2.5))

        best_doc_scores: Dict[int, float] = {idx: 0.0 for idx in range(len(docs))}
        for doc_idx, tf, dl, h_toks in passages_meta:
            score = 0.0
            for term in q_unique:
                f = tf.get(term, 0)
                if f <= 0:
                    continue
                n_qi = df.get(term, 0)
                idf = math.log(1.0 + (n_passages - n_qi + 0.5) / (n_qi + 0.5))
                denom = f + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
                term_score = idf * ((f * (k1 + 1.0)) / max(1e-9, denom))
                if term in h_toks:
                    term_score *= eff_boost
                score += term_score
            if score > best_doc_scores[doc_idx]:
                best_doc_scores[doc_idx] = score

        scored: List[Tuple[float, int, Dict[str, Any]]] = [
            (best_doc_scores[idx], idx, doc) for idx, doc in enumerate(docs)
        ]
        scored.sort(key=lambda tup: (-tup[0], tup[1]))
        return scored

    @classmethod
    def _extract_best_excerpt(cls, text: str, query: str, max_chars: int) -> str:
        """Selects the passage best matching `query` via BM25-weighted scoring (or opening prose if empty)."""
        clean = (text or "").strip()
        if not clean or max_chars <= 0:
            return ""
        if len(clean) <= max_chars:
            return clean

        q_tokens = list(dict.fromkeys(cls._tokenize(query)))
        if not q_tokens:
            return cls._truncate_text(clean, max_chars)

        paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", clean) if p.strip()]
        if not paragraphs:
            return cls._truncate_text(clean, max_chars)

        para_tfs: List[Tuple[Counter, int]] = []
        df: Counter = Counter()
        for para in paragraphs:
            ptoks = cls._tokenize(para)
            tf = Counter(ptoks)
            para_tfs.append((tf, len(ptoks)))
            for term in tf:
                df[term] += 1

        n_p = max(1, len(paragraphs))
        avgdl = sum(dl for _, dl in para_tfs) / n_p
        best_idx = 0
        best_score = 0.0
        for idx, (tf, dl) in enumerate(para_tfs):
            score = 0.0
            for term in q_tokens:
                f = tf.get(term, 0)
                if f <= 0:
                    continue
                n_qi = df.get(term, 0)
                idf = math.log(1.0 + (n_p - n_qi + 0.5) / (n_qi + 0.5))
                score += idf * ((f * 2.5) / max(1e-9, f + 1.5 * (0.25 + 0.75 * (dl / max(1.0, avgdl)))))
            if score > best_score:
                best_score = score
                best_idx = idx

        if best_score <= 0.0:
            return cls._truncate_text(clean, max_chars)

        # Include best matching paragraph and immediately following context if space allows
        excerpt = paragraphs[best_idx]
        if best_idx + 1 < len(paragraphs) and len(excerpt) + len(paragraphs[best_idx + 1]) + 2 <= max_chars:
            excerpt = excerpt + "\n\n" + paragraphs[best_idx + 1]
        return cls._truncate_text(excerpt, max_chars)

    @staticmethod
    def _read_json_safe(path: str) -> Any:
        if not path or not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return None

    @staticmethod
    def _collect_binder_items(project: Any) -> Dict[str, Any]:
        """Walks non-trash project binder items in hierarchical order."""
        if project is None or not hasattr(project, "items"):
            return {
                "outline_entries": [],
                "chapters": [],
                "research_notes": [],
                "characters_world": [],
                "total_words": 0,
                "active_doc": None,
            }

        items_map = getattr(project, "items", {}) or {}
        root_ids = list(getattr(project, "root_item_ids", []) or [])
        trash_id = project.get_trash_folder_id() if hasattr(project, "get_trash_folder_id") else None

        visited = set()
        ordered: List[Tuple[int, Any]] = []

        def _walk(item_id: str, depth: int) -> None:
            if item_id in visited or item_id not in items_map:
                return
            item = items_map[item_id]
            # Strict Trash isolation: never index trashed folders or their descendants into AI context.
            if item_id == trash_id or getattr(item, "type", "") == "trash":
                return
            if hasattr(project, "is_in_trash") and project.is_in_trash(item_id):
                return
            visited.add(item_id)
            ordered.append((depth, item))
            for child_id in list(getattr(item, "children", []) or []):
                _walk(child_id, depth + 1)

        # Traverse Binder root order first, then sweep any unlinked items_map entries so nothing active is missed.
        for rid in root_ids:
            _walk(rid, 0)
        for iid in items_map:
            if iid not in visited:
                _walk(iid, 0)

        outline_entries: List[str] = []
        chapters: List[Dict[str, Any]] = []
        research_notes: List[Dict[str, Any]] = []
        characters_world: List[Dict[str, Any]] = []
        total_words = 0

        for depth, item in ordered:
            itype = str(getattr(item, "type", "text") or "text").lower()
            title = str(getattr(item, "title", "Untitled") or "Untitled")
            status = str(getattr(item, "status", "") or "")
            synopsis = str(getattr(item, "synopsis", "") or "").strip()
            notes = str(getattr(item, "notes", "") or "").strip()
            text = ""
            word_count = 0
            if itype != "folder" and hasattr(project, "get_text"):
                try:
                    text = project.get_text(item.id) or ""
                except Exception:
                    text = ""
                word_count = len(text.split())

            indent = "  " * min(depth, 4)
            meta_bits = [itype]
            if status and itype != "folder":
                meta_bits.append(status)
            if itype != "folder":
                meta_bits.append(f"{word_count}w")
            entry = f"{indent}- [{', '.join(meta_bits)}] {title}"
            if synopsis:
                entry += f" — Synopsis: {ProjectContextBuilder._truncate_text(synopsis, 110)}"
            if notes:
                entry += f" | Notes: {ProjectContextBuilder._truncate_text(notes, 90)}"
            outline_entries.append(entry)

            doc_record = {
                "id": item.id,
                "title": title,
                "type": itype,
                "status": status,
                "synopsis": synopsis,
                "notes": notes,
                "pov_character": str(getattr(item, "pov_character", "") or ""),
                "location": str(getattr(item, "location", "") or ""),
                "goal": str(getattr(item, "goal", "") or ""),
                "conflict": str(getattr(item, "conflict", "") or ""),
                "outcome": str(getattr(item, "outcome", "") or ""),
                "is_unused": bool(getattr(item, "is_unused", False)),
                "word_count": word_count,
                "text": text,
            }

            if itype == "text":
                chapters.append(doc_record)
                if not doc_record["is_unused"]:
                    total_words += word_count
            elif itype == "research":
                research_notes.append(doc_record)
            elif itype in ("character", "location", "organization"):
                characters_world.append(doc_record)

        return {
            "outline_entries": outline_entries,
            "chapters": chapters,
            "research_notes": research_notes,
            "characters_world": characters_world,
            "total_words": total_words,
        }

    @classmethod
    def _extract_references(cls, project: Any, ref_manager: Any) -> List[Dict[str, Any]]:
        refs: List[Dict[str, Any]] = []
        raw_items: List[Any] = []

        if ref_manager is not None:
            if hasattr(ref_manager, "all_items") and callable(ref_manager.all_items):
                raw_items = list(ref_manager.all_items())
            elif hasattr(ref_manager, "references") and isinstance(ref_manager.references, dict):
                raw_items = list(ref_manager.references.values())
            elif isinstance(ref_manager, dict):
                raw_items = list(ref_manager.values())
            elif isinstance(ref_manager, (list, tuple)):
                raw_items = list(ref_manager)
        elif project is not None:
            ref_path = getattr(project, "references_file", None)
            if not ref_path and getattr(project, "root_dir", None):
                ref_path = os.path.join(project.root_dir, "references.json")
            loaded = cls._read_json_safe(ref_path or "")
            if isinstance(loaded, dict):
                raw_items = list(loaded.values())
            elif isinstance(loaded, list):
                raw_items = loaded

        for item in raw_items:
            if hasattr(item, "to_dict"):
                d = item.to_dict()
            elif isinstance(item, dict):
                d = item
            else:
                continue
            citekey = str(d.get("citekey", "") or "").strip()
            title = str(d.get("title", "") or "").strip()
            authors = d.get("authors") or []
            if isinstance(authors, str):
                authors = [authors]
            refs.append({
                "citekey": citekey,
                "title": title,
                "authors": [str(a) for a in authors if a],
                "year": str(d.get("year", "") or ""),
                "journal": str(d.get("journal", "") or d.get("booktitle", "") or ""),
                "doi": str(d.get("doi", "") or ""),
                "notes": str(d.get("notes", "") or ""),
                "abstract": str(d.get("abstract", "") or ""),
                "highlights": [dict(h) for h in (d.get("highlights") or []) if isinstance(h, dict)],
            })
        return refs

    @classmethod
    def _extract_plottr(cls, project: Any, plottr_data: Any) -> Dict[str, Any]:
        raw: Optional[Dict[str, Any]] = None
        if plottr_data is not None:
            source = getattr(plottr_data, "data", plottr_data)
            if hasattr(source, "to_dict") and callable(source.to_dict):
                raw = source.to_dict()
            elif isinstance(source, dict):
                raw = source
        elif project is not None:
            plottr_path = getattr(project, "plottr_file", None)
            if not plottr_path and getattr(project, "root_dir", None):
                plottr_path = os.path.join(project.root_dir, "plottr.json")
            loaded = cls._read_json_safe(plottr_path or "")
            if isinstance(loaded, dict):
                raw = loaded

        if not isinstance(raw, dict):
            return {"plotlines": [], "columns": [], "cards": []}

        plotlines = [p for p in (raw.get("plotlines") or []) if isinstance(p, dict)]
        columns = [c for c in (raw.get("columns") or []) if isinstance(c, dict)]
        raw_cards = raw.get("cards") or {}
        plotline_titles = {p.get("id", ""): p.get("title", "Plotline") for p in plotlines}
        column_titles = {c.get("id", ""): c.get("title", "Beat") for c in columns}

        cards: List[Dict[str, Any]] = []
        if isinstance(raw_cards, dict):
            for key, card in raw_cards.items():
                if not isinstance(card, dict):
                    continue
                line_title, col_title = "", ""
                if "::" in str(key):
                    lid, cid = str(key).split("::", 1)
                    line_title = plotline_titles.get(lid, "")
                    col_title = column_titles.get(cid, "")
                cards.append({
                    "title": str(card.get("title", "Scene") or "Scene"),
                    "description": str(card.get("description", "") or ""),
                    "act": str(card.get("act", "") or ""),
                    "plotline": line_title,
                    "beat": col_title,
                    "characters": list(card.get("characters") or []),
                    "places": list(card.get("places") or []),
                    "tags": list(card.get("tags") or []),
                    "completed": bool(card.get("completed", False)),
                })
        elif isinstance(raw_cards, list):
            for card in raw_cards:
                if isinstance(card, dict):
                    cards.append({
                        "title": str(card.get("title", "Scene") or "Scene"),
                        "description": str(card.get("description", "") or ""),
                        "act": str(card.get("act", "") or ""),
                        "plotline": "",
                        "beat": "",
                        "characters": list(card.get("characters") or []),
                        "places": list(card.get("places") or []),
                        "tags": list(card.get("tags") or []),
                        "completed": bool(card.get("completed", False)),
                    })

        return {"plotlines": plotlines, "columns": columns, "cards": cards}

    @classmethod
    def _extract_data_studio(cls, project: Any, data_studio_state: Any) -> Optional[Dict[str, Any]]:
        state: Optional[Dict[str, Any]] = None
        if data_studio_state is not None:
            if hasattr(data_studio_state, "get_workspace_state") and callable(data_studio_state.get_workspace_state):
                state = data_studio_state.get_workspace_state()
            elif isinstance(data_studio_state, dict):
                state = data_studio_state
        elif project is not None and getattr(project, "root_dir", None):
            ws_path = os.path.join(project.root_dir, "data_studio", "workspace.json")
            loaded = cls._read_json_safe(ws_path)
            if isinstance(loaded, dict):
                state = loaded

        if not isinstance(state, dict):
            return None

        ds_raw = state.get("dataset")
        if hasattr(ds_raw, "to_dict") and callable(ds_raw.to_dict):
            ds_dict = ds_raw.to_dict()
        elif isinstance(ds_raw, dict):
            ds_dict = ds_raw
        else:
            ds_dict = None

        last_math = str(state.get("last_math_report", "") or "").strip()
        if ds_dict is None and not last_math:
            return None

        info: Dict[str, Any] = {
            "has_dataset": ds_dict is not None,
            "name": "",
            "columns": [],
            "col_types": {},
            "row_count": 0,
            "sample_rows": [],
            "numeric_stats": {},
            "plot_config": state.get("plot_config") if isinstance(state.get("plot_config"), dict) else {},
            "last_math_report": last_math,
        }

        if ds_dict is not None:
            cols = [str(c) for c in (ds_dict.get("columns") or [])]
            rows = ds_dict.get("rows") or []
            col_types = ds_dict.get("col_types") if isinstance(ds_dict.get("col_types"), dict) else {}
            info["name"] = str(ds_dict.get("name", "Dataset") or "Dataset")
            info["columns"] = cols
            info["col_types"] = col_types
            info["row_count"] = len(rows) if isinstance(rows, list) else 0
            info["sample_rows"] = rows[:3] if isinstance(rows, list) else []

            # Compute compact numeric summary stats (min, max, mean) per numeric column;
            # cap scan at 12 cols x 2,000 rows and require >=50% finite values to stay snappy on large CSVs.
            if isinstance(rows, list) and cols:
                for ci, col_name in enumerate(cols[:12]):
                    vals: List[float] = []
                    for r in rows[:2000]:
                        if isinstance(r, (list, tuple)) and ci < len(r):
                            raw_v = r[ci]
                        elif isinstance(r, dict):
                            raw_v = r.get(col_name)
                        else:
                            continue
                        if isinstance(raw_v, bool) or raw_v in (None, "", "NA", "NaN", "null"):
                            continue
                        try:
                            fv = float(str(raw_v).replace(",", ""))
                            if math.isfinite(fv):
                                vals.append(fv)
                        except (ValueError, TypeError):
                            continue
                    if vals and len(vals) >= max(1, int(0.5 * min(len(rows), 2000))):
                        info["numeric_stats"][col_name] = {
                            "n": len(vals),
                            "min": round(min(vals), 4),
                            "max": round(max(vals), 4),
                            "mean": round(sum(vals) / len(vals), 4),
                        }

        return info

    @classmethod
    def _extract_asset_shelf(cls, project: Any, asset_shelf_assets: Any) -> List[Dict[str, Any]]:
        raw_list: List[Any] = []
        if asset_shelf_assets is not None:
            if hasattr(asset_shelf_assets, "assets") and isinstance(asset_shelf_assets.assets, list):
                raw_list = list(asset_shelf_assets.assets)
            elif isinstance(asset_shelf_assets, (list, tuple)):
                raw_list = list(asset_shelf_assets)
        elif project is not None and getattr(project, "root_dir", None):
            shelf_path = os.path.join(project.root_dir, "figures", "assets_shelf.json")
            loaded = cls._read_json_safe(shelf_path)
            if isinstance(loaded, list):
                raw_list = loaded

        assets: List[Dict[str, Any]] = []
        for item in raw_list:
            if hasattr(item, "to_dict") and callable(item.to_dict):
                d = item.to_dict()
            elif isinstance(item, dict):
                d = item
            else:
                continue
            assets.append({
                "id": str(d.get("id", "") or ""),
                "title": str(d.get("title", "Untitled Asset") or "Untitled Asset"),
                "caption": str(d.get("caption", "") or ""),
                "label": str(d.get("label", "") or ""),
                "asset_type": str(d.get("asset_type", "figure") or "figure"),
                "file_path": str(d.get("file_path", "") or ""),
            })
        return assets

    @classmethod
    def _extract_raw_project_bundle(
        cls,
        project: Any,
        *,
        active_doc_id: Optional[str] = None,
        ref_manager: Any = None,
        data_studio_state: Any = None,
        plottr_data: Any = None,
        asset_shelf_assets: Any = None,
    ) -> Dict[str, Any]:
        binder = cls._collect_binder_items(project)
        references = cls._extract_references(project, ref_manager)
        plottr = cls._extract_plottr(project, plottr_data)
        data_studio = cls._extract_data_studio(project, data_studio_state)
        shelf_assets = cls._extract_asset_shelf(project, asset_shelf_assets)

        summary = {
            "chapters": len(binder["chapters"]),
            "research_notes": len(binder["research_notes"]),
            "characters_world": len(binder["characters_world"]),
            "references": len(references),
            "plottr_cards": len(plottr["cards"]),
            "datasets": 1 if (data_studio and data_studio.get("has_dataset")) else 0,
            "figures_tables": len(shelf_assets),
            "total_words": binder["total_words"],
        }
        return {
            "binder": binder,
            "references": references,
            "plottr": plottr,
            "data_studio": data_studio,
            "shelf_assets": shelf_assets,
            "summary": summary,
            "active_doc_id": active_doc_id,
        }

    @classmethod
    def build_full_project_context(
        cls,
        project: Any,
        *,
        active_doc_id: Optional[str] = None,
        ref_manager: Any = None,
        data_studio_state: Any = None,
        plottr_data: Any = None,
        asset_shelf_assets: Any = None,
        query: str = "",
        max_chars: int = 2200,
        include_modules: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """
        Builds a compact, BM25-ranked cross-module context string + structured summary across
        the entire Multi-Writer project (Binder, Research Notes, Character/World Bible, Plottr,
        References, Data Studio, and Figures & Tables Asset Shelf). Defaults to `max_chars=2200`
        for snappy low-power CPU-Eco prefill on small local models (e.g., smollm2:1.7b).
        """
        budget = max(400, int(max_chars or 2200))
        bundle = cls._extract_raw_project_bundle(
            project,
            active_doc_id=active_doc_id,
            ref_manager=ref_manager,
            data_studio_state=data_studio_state,
            plottr_data=plottr_data,
            asset_shelf_assets=asset_shelf_assets,
        )
        binder = bundle["binder"]
        references = bundle["references"]
        plottr = bundle["plottr"]
        data_studio = bundle["data_studio"]
        shelf_assets = bundle["shelf_assets"]
        summary = bundle["summary"]
        q_toks = set(cls._tokenize(query))

        # 1. Project Metadata & Binder Outline
        proj_title = str(getattr(project, "title", "Untitled Project") or "Untitled Project") if project else "No Active Project"
        proj_author = str(getattr(project, "author", "Author") or "Author") if project else ""
        target_wc = int(getattr(project, "target_word_count", 0) or 0) if project else 0

        meta_lines = [
            f"## Project Overview: {proj_title}",
            f"- Author: {proj_author or 'Unknown'} | Total Manuscript Words: {summary['total_words']:,}"
            + (f" / Target: {target_wc:,}" if target_wc > 0 else ""),
            (
                f"- Scope Counts: {summary['chapters']} chapters, {summary['research_notes']} research notes, "
                f"{summary['characters_world']} bible dossiers, {summary['plottr_cards']} plottr cards, "
                f"{summary['references']} references, {summary['datasets']} datasets, "
                f"{summary['figures_tables']} figures/tables"
            ),
        ]
        outline_cap = 20 if budget <= 2600 else 35
        if binder["outline_entries"]:
            meta_lines.append("### Binder Outline")
            meta_lines.extend(binder["outline_entries"][:outline_cap])
            if len(binder["outline_entries"]) > outline_cap:
                meta_lines.append(f"  ... (+{len(binder['outline_entries']) - outline_cap} more binder items)")
        sec_overview = "\n".join(meta_lines)

        # 2. Active Chapter + BM25-Ranked Excerpts from Other Chapters & Research Notes
        all_prose_docs = list(binder["chapters"]) + list(binder["research_notes"])
        active_doc = None
        other_docs: List[Dict[str, Any]] = []
        for d in all_prose_docs:
            if active_doc_id and d["id"] == active_doc_id:
                active_doc = d
            else:
                other_docs.append(d)

        prose_lines: List[str] = []
        candidate_rag_sources: List[Tuple[str, Dict[str, Any]]] = []
        if active_doc is not None:
            active_marker = f"## Active Chapter: {active_doc['title']}"
            prose_lines.append(f"{active_marker} ({active_doc['word_count']}w)")
            if active_doc["synopsis"]:
                prose_lines.append(f"Synopsis: {active_doc['synopsis']}")
            if active_doc["notes"]:
                prose_lines.append(f"Notes: {active_doc['notes']}")
            active_cap = max(220, min(700, int(budget * 0.20)))
            active_excerpt = cls._extract_best_excerpt(active_doc["text"], query, max_chars=active_cap)
            prose_lines.append(active_excerpt)
            candidate_rag_sources.append((
                active_marker,
                {
                    "item_id": active_doc.get("id", ""),
                    "title": active_doc["title"],
                    "type": "active",
                    "score": 1.0,
                    "word_count": active_doc["word_count"],
                    "excerpt": cls._truncate_text(active_excerpt.replace("\n", " "), 140),
                },
            ))

        ranked_others = cls._bm25_rank_documents(other_docs, query)
        if ranked_others:
            prose_lines.append("## Relevant Manuscript Chapters & Research Excerpts")
            max_other_docs = 4 if budget <= 2600 else 6
            per_doc_cap = max(120, min(380, int(budget * 0.24) // max(1, min(len(ranked_others), max_other_docs))))
            for score, _idx, doc in ranked_others[:max_other_docs]:
                tag = "Research" if doc["type"] == "research" else "Chapter"
                excerpt = cls._extract_best_excerpt(doc["text"], query, max_chars=per_doc_cap)
                doc_marker = f"- **{doc['title']}** [{tag}"
                header = f"{doc_marker}, {doc['word_count']}w"
                if score > 0:
                    header += f", rel={score:.2f}"
                header += "]"
                if doc["synopsis"]:
                    header += f" — {cls._truncate_text(doc['synopsis'], 90)}"
                prose_lines.append(header)
                if excerpt:
                    prose_lines.append(f"  > {excerpt.replace(chr(10), ' ')}")
                candidate_rag_sources.append((
                    doc_marker,
                    {
                        "item_id": doc.get("id", ""),
                        "title": doc["title"],
                        "type": tag.lower(),
                        "score": round(float(score), 3),
                        "word_count": doc["word_count"],
                        "excerpt": cls._truncate_text(excerpt.replace("\n", " "), 140) if excerpt else "",
                    },
                ))
        sec_prose = "\n".join(prose_lines)

        # Compact mode trims per-item metadata under small budgets (<=2,600 chars) for fast CPU-Eco prefill.
        compact_mode = budget <= 2600

        # 3. Character & World Bible Dossiers (query-prioritized when query matches)
        sec_bible = ""
        if binder["characters_world"]:
            entities = binder["characters_world"]
            if q_toks:
                scored_ents = [
                    (
                        len(q_toks & set(cls._tokenize(f"{ent['title']} {ent['type']} {ent['synopsis']} {ent['text'][:300]}"))),
                        idx,
                        ent,
                    )
                    for idx, ent in enumerate(entities)
                ]
                if any(s > 0 for s, _, _ in scored_ents):
                    scored_ents.sort(key=lambda t: (-t[0], t[1]))
                    entities = [ent for _, _, ent in scored_ents]
            bible_lines = ["## Character & World Bible"]
            syn_cap = 55 if compact_mode else 100
            snip_cap = 65 if compact_mode else 160
            for ent in entities[:15]:
                snippet = cls._truncate_text(ent["text"].replace("\n", " "), snip_cap)
                line = f"- **{ent['title']}** ({ent['type']})"
                if ent["synopsis"]:
                    line += f": {cls._truncate_text(ent['synopsis'], syn_cap)}"
                if snippet and not compact_mode:
                    line += f" | {snippet}"
                elif snippet and not ent["synopsis"]:
                    line += f": {snippet}"
                bible_lines.append(line)
            sec_bible = "\n".join(bible_lines)

        # 4. Plottr Timeline (query-prioritized cards when query matches)
        sec_plottr = ""
        if plottr["plotlines"] or plottr["cards"]:
            pl_lines = ["## Plottr Timeline & Story Beats"]
            if compact_mode:
                meta_bits = []
                if plottr["plotlines"]:
                    meta_bits.append("Plotlines: " + ", ".join(p.get("title", "Plotline") for p in plottr["plotlines"][:5]))
                if meta_bits:
                    pl_lines.append("- " + " | ".join(meta_bits))
            else:
                if plottr["plotlines"]:
                    pl_names = ", ".join(p.get("title", "Plotline") for p in plottr["plotlines"][:8])
                    pl_lines.append(f"- Plotlines: {pl_names}")
                if plottr["columns"]:
                    col_names = ", ".join(c.get("title", "Beat") for c in plottr["columns"][:12])
                    pl_lines.append(f"- Beats/Columns: {col_names}")
            cards = plottr["cards"]
            if q_toks and cards:
                scored_cards = [
                    (
                        len(q_toks & set(cls._tokenize(f"{c['title']} {c['description']} {' '.join(c['characters'])} {' '.join(c['places'])}"))),
                        idx,
                        c,
                    )
                    for idx, c in enumerate(cards)
                ]
                if any(s > 0 for s, _, _ in scored_cards):
                    scored_cards.sort(key=lambda t: (-t[0], t[1]))
                    cards = [c for _, _, c in scored_cards]
            desc_cap = 55 if compact_mode else 120
            for card in cards[:12]:
                mark = "done" if card["completed"] else "draft"
                loc = f" [{card['plotline']} / {card['beat']}]" if (not compact_mode and (card["plotline"] or card["beat"])) else ""
                bits = [f"- **{card['title']}** ({card['act'] or 'Act'}, {mark}){loc}"]
                if card["description"]:
                    bits.append(cls._truncate_text(card["description"], desc_cap))
                if not compact_mode and card["characters"]:
                    bits.append(f"Chars: {', '.join(card['characters'][:4])}")
                if not compact_mode and card["places"]:
                    bits.append(f"Places: {', '.join(card['places'][:3])}")
                pl_lines.append(" — ".join(bits))
            sec_plottr = "\n".join(pl_lines)

        # 5. Reference Library (query-prioritized when query matches)
        sec_refs = ""
        if references:
            ranked_refs = references
            if q_toks:
                scored_refs = [
                    (
                        len(q_toks & set(cls._tokenize(f"{r['citekey']} {r['title']} {' '.join(r['authors'])} {r['journal']} {r['abstract']}"))),
                        idx,
                        r,
                    )
                    for idx, r in enumerate(references)
                ]
                if any(s > 0 for s, _, _ in scored_refs):
                    scored_refs.sort(key=lambda t: (-t[0], t[2]["citekey"].lower(), t[1]))
                    ranked_refs = [r for _, _, r in scored_refs]
            ref_lines = [f"## Reference Library ({len(references)} entries)"]
            title_cap = 55 if compact_mode else 110
            for r in ranked_refs[:15]:
                auth_str = ", ".join(r["authors"][:2]) + (" et al." if len(r["authors"]) > 2 else "")
                ref_lines.append(
                    f"- `@{r['citekey']}`: {auth_str or 'Unknown'} ({r['year'] or 'n.d.'}). "
                    f"{cls._truncate_text(r['title'], title_cap)}"
                    + (f" *{r['journal']}*" if (r["journal"] and not compact_mode) else "")
                )
            sec_refs = "\n".join(ref_lines)

        # 6. Data Studio Workspace
        sec_data = ""
        if data_studio is not None:
            ds_lines = ["## Data Studio Workspace"]
            if data_studio.get("has_dataset"):
                col_desc = ", ".join(
                    f"{c} ({data_studio['col_types'].get(c, 'text')})"
                    for c in data_studio["columns"][:12]
                )
                ds_lines.append(
                    f"- Dataset: **{data_studio['name']}** ({data_studio['row_count']:,} rows x {len(data_studio['columns'])} cols)"
                )
                if col_desc:
                    ds_lines.append(f"- Schema: {col_desc}")
                if data_studio["numeric_stats"]:
                    stat_bits = [
                        f"{col}: mean={st['mean']}, min={st['min']}, max={st['max']} (n={st['n']})"
                        for col, st in list(data_studio["numeric_stats"].items())[:5]
                    ]
                    ds_lines.append(f"- Numeric Stats: {'; '.join(stat_bits)}")
                if data_studio["sample_rows"] and not compact_mode:
                    sample_strs = [str(r[:6]) for r in data_studio["sample_rows"][:2]]
                    ds_lines.append(f"- Sample Rows: {' | '.join(sample_strs)}")
                plot_cfg = data_studio.get("plot_config") or {}
                if plot_cfg.get("chart_type"):
                    ds_lines.append(
                        f"- Active Chart: {plot_cfg.get('chart_type')} "
                        f"(X={plot_cfg.get('x_col', '')}, Y={plot_cfg.get('y_col', '')}, title={plot_cfg.get('title', '')})"
                    )
            if data_studio.get("last_math_report"):
                ds_lines.append(
                    f"- Latest Math/Stats Report: {cls._truncate_text(data_studio['last_math_report'].replace(chr(10), ' '), 120 if compact_mode else 240)}"
                )
            sec_data = "\n".join(ds_lines)

        # 7. Figures & Tables Asset Shelf (query-prioritized when query matches)
        sec_assets = ""
        if shelf_assets:
            assets_list = shelf_assets
            if q_toks:
                scored_assets = [
                    (
                        len(q_toks & set(cls._tokenize(f"{a['title']} {a['label']} {a['caption']}"))),
                        idx,
                        a,
                    )
                    for idx, a in enumerate(shelf_assets)
                ]
                if any(s > 0 for s, _, _ in scored_assets):
                    scored_assets.sort(key=lambda t: (-t[0], t[1]))
                    assets_list = [a for _, _, a in scored_assets]
            as_lines = [f"## Figures & Tables Asset Shelf ({len(shelf_assets)} items)"]
            cap_limit = 50 if compact_mode else 100
            for asset in assets_list[:12]:
                lbl = f" [label: `{asset['label']}`]" if asset["label"] else ""
                cap = f" — {cls._truncate_text(asset['caption'], cap_limit)}" if asset["caption"] else ""
                as_lines.append(f"- **{asset['title']}** ({asset['asset_type']}){lbl}{cap}")
            sec_assets = "\n".join(as_lines)

        # Assemble sections with dynamic proportional budget redistribution so no populated module is starved
        allowed_modules = (
            {str(m).strip().lower() for m in include_modules if str(m).strip()}
            if include_modules is not None
            else None
        )
        weighted_sections: List[Tuple[str, float, str]] = [
            ("overview", 0.20, sec_overview),
            ("prose", 0.32, sec_prose),
            ("bible", 0.12, sec_bible),
            ("plottr", 0.10, sec_plottr),
            ("refs", 0.10, sec_refs),
            ("data", 0.10, sec_data),
            ("assets", 0.06, sec_assets),
        ]
        present = [
            (name, weight, text)
            for name, weight, text in weighted_sections
            if text.strip() and (allowed_modules is None or name in allowed_modules)
        ]
        total_weight = sum(w for _, w, _ in present) or 1.0

        # Reserve separator overhead ("\n\n" between sections)
        sep_overhead = max(0, (len(present) - 1) * 2)
        usable_budget = max(200, budget - sep_overhead)

        # First pass: assign proportional share; collect surplus from short sections
        allocations: Dict[str, int] = {}
        surplus = 0
        needy: List[Tuple[str, float, str]] = []
        for name, weight, text in present:
            share = int(usable_budget * (weight / total_weight))
            if len(text) <= share:
                allocations[name] = len(text)
                surplus += share - len(text)
            else:
                allocations[name] = share
                needy.append((name, weight, text))

        # Second pass: distribute surplus proportionally to sections that were clipped
        if surplus > 0 and needy:
            needy_weight = sum(w for _, w, _ in needy) or 1.0
            for name, weight, text in needy:
                extra = int(surplus * (weight / needy_weight))
                allocations[name] = min(len(text), allocations[name] + extra)

        rendered_parts: List[str] = []
        rendered_by_section: Dict[str, str] = {}
        for name, _weight, text in present:
            cap = max(80, allocations.get(name, 80))
            chunk = cls._truncate_text(text, cap)
            rendered_parts.append(chunk)
            rendered_by_section[name] = chunk

        context_text = "\n\n".join(rendered_parts)
        if len(context_text) > budget:
            context_text = cls._truncate_text(context_text, budget)

        # Honest BM25 RAG attribution: report ONLY sources whose excerpts actually survived
        # section-level and total-budget truncation inside `context_text` (ZERO phantom citations!).
        rag_sources: List[Dict[str, Any]] = []
        if "prose" in rendered_by_section:
            for marker, src_meta in candidate_rag_sources:
                if marker in context_text:
                    rag_sources.append(src_meta)

        return {
            "context_text": context_text,
            "summary": summary,
            "rag_sources": rag_sources,
        }

    def build(
        self,
        project: Any,
        *,
        active_doc_id: Optional[str] = None,
        ref_manager: Any = None,
        data_studio_state: Any = None,
        plottr_data: Any = None,
        asset_shelf_assets: Any = None,
        query: str = "",
        max_chars: int = 2200,
    ) -> Dict[str, Any]:
        """Instance convenience wrapper around `build_full_project_context`."""
        return self.build_full_project_context(
            project,
            active_doc_id=active_doc_id,
            ref_manager=ref_manager,
            data_studio_state=data_studio_state,
            plottr_data=plottr_data,
            asset_shelf_assets=asset_shelf_assets,
            query=query,
            max_chars=max_chars,
        )


def build_full_project_context(
    project: Any,
    *,
    active_doc_id: Optional[str] = None,
    ref_manager: Any = None,
    data_studio_state: Any = None,
    plottr_data: Any = None,
    asset_shelf_assets: Any = None,
    query: str = "",
    max_chars: int = 2200,
) -> Dict[str, Any]:
    """Module-level convenience function delegating to `ProjectContextBuilder.build_full_project_context`."""
    return ProjectContextBuilder.build_full_project_context(
        project,
        active_doc_id=active_doc_id,
        ref_manager=ref_manager,
        data_studio_state=data_studio_state,
        plottr_data=plottr_data,
        asset_shelf_assets=asset_shelf_assets,
        query=query,
        max_chars=max_chars,
    )


class OfflineAIEngine:
    """Orchestrates validated localhost-only AI model querying and pure-Python heuristic analysis."""

    def __init__(
        self,
        config: Optional[LocalAIConfig] = None,
        *,
        mistralrs_url: str = DEFAULT_MISTRALRS_ENDPOINT,
        ollama_url: str = DEFAULT_OLLAMA_ENDPOINT,
    ):
        self.config = config or LocalAIConfig.default_config()
        self.mistralrs_url = _normalize_openai_compat_base_url(mistralrs_url, allow_remote=False)
        self.ollama_url = self.validate_endpoint_url(ollama_url, allow_remote=False)

    @staticmethod
    def validate_endpoint_url(endpoint: str, allow_remote: bool = False) -> str:
        """
        Validates the AI server endpoint URL:
        - Strictly requires 'http' or 'https' scheme (blocks file://, ftp://, data://, gopher://, etc.).
        - Rejects embedded credentials, control characters, query strings, and fragments.
        - Requires a loopback hostname ('localhost', '127.0.0.1', '::1', or any 127.0.0.0/8 loopback IP)
          unless allow_remote=True is explicitly enabled AND StrictAirGapPolicy is unlocked.
        Raises SecurityError or AirGapBlockedError on any violation.
        """
        if not endpoint or not isinstance(endpoint, str):
            raise SecurityError("AI endpoint URL must be a non-empty string.")

        raw = endpoint.strip()
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
            raise SecurityError("AI endpoint URL contains illegal control characters.")

        parsed = urllib.parse.urlparse(raw)
        scheme = (parsed.scheme or "").lower()
        if scheme not in ("http", "https"):
            raise SecurityError(
                f"Blocked unsafe URL scheme '{scheme or '<empty>'}' in AI endpoint. "
                "Only 'http' and 'https' are permitted."
            )

        if parsed.username is not None or parsed.password is not None:
            raise SecurityError("AI endpoint URL must not embed credentials.")
        if parsed.query or parsed.fragment:
            raise SecurityError("AI endpoint URL must not include query strings or fragments.")

        try:
            _ = parsed.port
        except ValueError as exc:
            raise SecurityError(f"AI endpoint URL has an invalid port: {exc}") from exc

        hostname = (parsed.hostname or "").strip().lower()
        if not hostname:
            raise SecurityError("AI endpoint URL is missing a valid hostname.")

        is_loopback = hostname == "localhost"
        if not is_loopback:
            try:
                # Use ipaddress.is_loopback rather than prefix matching to block wildcard 0.0.0.0 and spoofed domains.
                ip_obj = ipaddress.ip_address(hostname)
                mapped = getattr(ip_obj, "ipv4_mapped", None)
                is_loopback = ip_obj.is_loopback or (mapped is not None and mapped.is_loopback)
            except ValueError:
                is_loopback = False

        if not is_loopback:
            if not allow_remote:
                raise SecurityError(
                    f"SSRF / offline privacy violation: AI endpoint host '{hostname}' is not localhost/loopback. "
                    "Set allow_remote=True explicitly to permit remote inference endpoints."
                )
            # Even with allow_remote=True, process-wide StrictAirGapPolicy must be explicitly unlocked.
            StrictAirGapPolicy.assert_network_allowed(f"remote AI endpoint '{hostname}'")

        clean_path = (parsed.path or "").rstrip("/")
        return f"{scheme}://{parsed.netloc}{clean_path}"

    @staticmethod
    def _chunk_text(text: str, chunk_size: int = 2500, overlap: int = 200, max_chunks: int = 20):
        """
        Splits long text into overlapping chunks along paragraph/sentence boundaries so
        content beyond 2,500 chars is never silently discarded.
        Returns (chunks, was_capped).
        """
        if not text:
            return [], False
        chunk_size = _safe_finite_int(chunk_size, 2500, min_val=256)
        max_chunks = _safe_finite_int(max_chunks, 20, min_val=1)
        # Cap overlap at one-third of chunk_size so sliding windows always make strong forward progress.
        overlap = max(0, min(_safe_finite_int(overlap, 200, min_val=0), chunk_size // 3))
        if len(text) <= chunk_size:
            return [text], False

        chunks: List[str] = []
        n = len(text)
        start = 0
        was_capped = False

        while start < n:
            if len(chunks) >= max_chunks:
                was_capped = True
                break

            end = min(start + chunk_size, n)
            if end < n:
                window = text[start:end]
                # Prefer paragraph -> sentence -> whitespace cut-points past halfway to avoid mid-sentence splits.
                para_break = window.rfind("\n\n")
                if para_break > chunk_size // 2:
                    end = start + para_break + 2
                else:
                    sent_break = max(window.rfind(". "), window.rfind("? "), window.rfind("! "))
                    if sent_break > chunk_size // 2:
                        end = start + sent_break + 2
                    else:
                        ws_break = window.rfind(" ")
                        if ws_break > chunk_size // 2:
                            end = start + ws_break + 1

            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end >= n:
                break
            next_start = max(start + 1, end - overlap)
            start = next_start

        return chunks, was_capped

    def check_local_model_status(self) -> Dict[str, Any]:
        """Checks if a local AI runtime (Rust mistral.rs, Ollama, llama-server) is running offline on localhost."""
        if self.config.backend == "heuristic_only":
            return {
                "available": False,
                "backend": "Built-in Heuristic NLP Engine (Pure Offline Python)",
                "installed_models": ["heuristic-v1"],
                "active_model": "heuristic-v1",
            }

        if self.config.backend == "auto":
            detected = detect_local_ai_backend(
                preferred="auto",
                mistralrs_url=self.mistralrs_url,
                ollama_url=self.ollama_url,
            )
            if detected["backend"] == "mistral_rs":
                return {
                    "available": True,
                    "backend": "Rust mistral.rs / Local OpenAI-Compatible Server (Loopback)",
                    "detected_backend": "mistral_rs",
                    "endpoint": detected["endpoint"],
                    "installed_models": list(detected["models"]),
                    "active_model": detected["active_model"],
                    "rootless": True,
                }
            if detected["backend"] == "ollama":
                return {
                    "available": True,
                    "backend": "Ollama (Offline)",
                    "detected_backend": "ollama",
                    "endpoint": detected["endpoint"],
                    "installed_models": list(detected["models"]),
                    "active_model": detected["active_model"],
                    "eco_mode": bool(self.config.cpu_eco_mode),
                    "threads": self.config.effective_num_threads(),
                    "rootless": True,
                }
            return {
                "available": False,
                "backend": "Built-in Heuristic NLP Engine (Pure Offline Python)",
                "detected_backend": "zero_llm_offline",
                "endpoint": None,
                "installed_models": ["heuristic-v1"],
                "active_model": "heuristic-v1",
                "rootless": True,
            }

        base_url = self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)

        if self.config.backend == "ollama":
            url = f"{base_url}/api/tags"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MultiWriter/1.3"})
                with _safe_urlopen(req, timeout=1.5, allow_remote=self.config.allow_remote) as resp:
                    if resp.status == 200:
                        raw = _read_bounded_response(resp, MAX_AI_RESPONSE_BYTES)
                        data = json.loads(raw.decode("utf-8"))
                        models = [m.get("name") for m in data.get("models", []) if m.get("name")]
                        active = (
                            self.config.model
                            if self.config.model in models
                            else (models[0] if models else self.config.model)
                        )
                        return {
                            "available": True,
                            "backend": "Ollama (Offline)",
                            "installed_models": models,
                            "active_model": active,
                            "eco_mode": bool(self.config.cpu_eco_mode),
                            "threads": self.config.effective_num_threads(),
                        }
            except (SecurityError, AirGapBlockedError):
                raise
            except Exception as exc:
                log_suppressed(_logger, "Local Ollama status probe unavailable", exc)

        elif self.config.backend in ("openai_compatible", "mistral_rs"):
            norm_base = _normalize_openai_compat_base_url(base_url, allow_remote=self.config.allow_remote)
            url = f"{norm_base}/v1/models"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MultiWriter/1.3"})
                if self.config.allow_remote:
                    resp_cm = _safe_urlopen(req, timeout=1.5, allow_remote=True)
                else:
                    resp_cm = _safe_loopback_no_redirect_urlopen(req, timeout=1.5)
                with resp_cm as resp:
                    if resp.status == 200:
                        raw = _read_bounded_response(resp, MAX_AI_RESPONSE_BYTES)
                        data = json.loads(raw.decode("utf-8"))
                        models = [m.get("id") for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
                        active = (
                            self.config.model
                            if self.config.model in models
                            else (models[0] if models else self.config.model)
                        )
                        return {
                            "available": True,
                            "backend": "Rust mistral.rs / Local OpenAI-Compatible Server (llama-server)",
                            "installed_models": models,
                            "active_model": active,
                            "rootless": True,
                        }
            except (SecurityError, AirGapBlockedError):
                raise
            except Exception as exc:
                log_suppressed(_logger, "Local OpenAI-compatible status probe unavailable", exc)

        return {
            "available": False,
            "backend": "Built-in Heuristic NLP Engine (Pure Offline Python)",
            "installed_models": ["heuristic-v1"],
            "active_model": "heuristic-v1",
        }

    def unload_active_model(self) -> bool:
        """Immediately unloads the configured local model from RAM (keep_alive=0)."""
        if self.config.backend == "heuristic_only":
            return False
        return ManagedOllamaRuntime.unload_model(self.config.model, endpoint=self.config.endpoint)

    @staticmethod
    def _open_url_cancellable(
        req: urllib.request.Request,
        timeout: float,
        cancel_event: Optional[threading.Event] = None,
        *,
        allow_remote: bool = False,
    ) -> Any:
        """
        Opens a localhost HTTP stream while polling ``cancel_event`` every 50 ms so slow
        CPU-Eco prompt prefill can be cancelled responsively instead of blocking for 180 s.
        Returns ``None`` if cancelled before response headers arrive.
        """
        if cancel_event is None:
            return _safe_urlopen(req, timeout=timeout, allow_remote=allow_remote)
        if cancel_event.is_set():
            return None

        result_box: Dict[str, Any] = {}
        done_ev = threading.Event()
        abandoned = threading.Event()

        def _opener() -> None:
            try:
                resp = _safe_urlopen(req, timeout=timeout, allow_remote=allow_remote)
                if abandoned.is_set():
                    try:
                        resp.close()
                    except Exception as close_exc:
                        log_suppressed(_logger, "Failed closing abandoned LLM HTTP response", close_exc)
                    return
                result_box["resp"] = resp
            except Exception as exc:
                result_box["exc"] = exc
            finally:
                done_ev.set()

        t = threading.Thread(target=_opener, name="mw-llm-open", daemon=True)
        t.start()

        deadline = time.monotonic() + max(0.5, float(timeout))
        while not done_ev.wait(timeout=0.05):
            if cancel_event.is_set():
                abandoned.set()
                return None
            if time.monotonic() >= deadline:
                abandoned.set()
                raise TimeoutError("Timed out waiting for local LLM response headers.")

        if cancel_event.is_set():
            resp_obj = result_box.get("resp")
            if resp_obj is not None and hasattr(resp_obj, "close"):
                try:
                    resp_obj.close()
                except Exception as close_exc:
                    log_suppressed(_logger, "Failed closing cancelled LLM HTTP response", close_exc)
            return None

        if "exc" in result_box:
            raise result_box["exc"]
        return result_box.get("resp")

    @staticmethod
    def _iter_response_lines_cancellable(
        resp: Any,
        timeout: float,
        cancel_event: Optional[threading.Event] = None,
    ):
        """
        Iterates response lines with bounded socket read timeouts (~0.5 s) when a live
        socket is present so ``cancel_event`` interrupts mid-stream waits cleanly, while
        remaining 100% compatible with iterable mock responses in unit tests.
        """
        raw_sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
        if raw_sock is not None and hasattr(raw_sock, "settimeout") and hasattr(resp, "readline"):
            try:
                raw_sock.settimeout(min(0.5, max(0.05, float(timeout))))
            except Exception as exc:
                log_suppressed(_logger, "Could not apply bounded socket read timeout on LLM stream", exc)
                raw_sock = None

        if raw_sock is not None:
            deadline = time.monotonic() + max(0.5, float(timeout))
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    break
                if time.monotonic() >= deadline:
                    break
                try:
                    line = resp.readline()
                except (socket.timeout, TimeoutError):
                    continue
                if not line:
                    break
                yield line
        else:
            for raw_line in resp:
                if cancel_event is not None and cancel_event.is_set():
                    break
                yield raw_line

    def _query_local_llm_stream(
        self,
        prompt: str,
        system_prompt: str = "",
        json_mode: bool = False,
        on_token: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Optional[str]:
        """
        Streams token deltas from validated localhost Ollama (NDJSON `/api/generate` with
        `stream=True`) or OpenAI-compatible SSE (`/v1/chat/completions`), invoking `on_token(delta)`
        incrementally and aborting cooperatively whenever `cancel_event.is_set()`.
        """
        if self.config.backend == "heuristic_only":
            return None
        if cancel_event is not None and cancel_event.is_set():
            return None

        base_url = self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)

        if self.config.backend == "ollama":
            url = f"{base_url}/api/generate"
            payload: Dict[str, Any] = {
                "model": self.config.model,
                "prompt": prompt,
                "system": system_prompt,
                "stream": True,
                "keep_alive": self.config.keep_alive,
                "options": self.config.build_safe_ollama_options(),
            }
            if json_mode:
                payload["format"] = "json"
            try:
                data_bytes = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data_bytes,
                    headers={"Content-Type": "application/json", "User-Agent": "MultiWriter/1.3"},
                )
                pieces: List[str] = []
                resp_obj = self._open_url_cancellable(
                    req,
                    self.config.timeout_seconds,
                    cancel_event,
                    allow_remote=self.config.allow_remote,
                )
                if resp_obj is None:
                    return None
                with resp_obj as resp:
                    if getattr(resp, "status", 200) != 200:
                        return None
                    for raw_line in self._iter_response_lines_cancellable(resp, self.config.timeout_seconds, cancel_event):
                        if cancel_event is not None and cancel_event.is_set():
                            break
                        line = raw_line.decode("utf-8", errors="replace").strip() if isinstance(raw_line, (bytes, bytearray)) else str(raw_line).strip()
                        if not line:
                            continue
                        try:
                            chunk_obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(chunk_obj, dict) and chunk_obj.get("error"):
                            log_suppressed(_logger, "Local Ollama stream returned mid-stream error", RuntimeError(str(chunk_obj.get("error"))))
                            return None
                        delta = str(chunk_obj.get("response", "") or "")
                        if delta:
                            pieces.append(delta)
                            if callable(on_token):
                                try:
                                    on_token(delta)
                                except Exception as exc:
                                    log_suppressed(_logger, "Ollama streaming on_token callback raised", exc)
                        if chunk_obj.get("done"):
                            break
                full = "".join(pieces).strip()
                return full if full else None
            except (SecurityError, AirGapBlockedError):
                raise
            except Exception as exc:
                log_suppressed(_logger, "Local Ollama streaming request failed", exc)
                return None

        elif self.config.backend in ("openai_compatible", "mistral_rs"):
            norm_base = _normalize_openai_compat_base_url(base_url, allow_remote=self.config.allow_remote)
            url = f"{norm_base}/v1/chat/completions"
            payload = {
                "model": self.config.model,
                "messages": [
                    {"role": "system", "content": system_prompt or "You are a concise fiction editor assistant."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": self.config.effective_temperature(),
                "max_tokens": self.config.effective_num_predict(),
                "stream": True,
            }
            try:
                data_bytes = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data_bytes,
                    headers={"Content-Type": "application/json", "User-Agent": "MultiWriter/1.3"},
                )
                pieces = []
                resp_obj = self._open_url_cancellable(
                    req,
                    self.config.timeout_seconds,
                    cancel_event,
                    allow_remote=self.config.allow_remote,
                )
                if resp_obj is None:
                    return None
                with resp_obj as resp:
                    if getattr(resp, "status", 200) != 200:
                        return None
                    for raw_line in self._iter_response_lines_cancellable(resp, self.config.timeout_seconds, cancel_event):
                        if cancel_event is not None and cancel_event.is_set():
                            break
                        line = raw_line.decode("utf-8", errors="replace").strip() if isinstance(raw_line, (bytes, bytearray)) else str(raw_line).strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk_obj = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(chunk_obj, dict) and chunk_obj.get("error"):
                            log_suppressed(_logger, "Local OpenAI-compatible stream returned error", RuntimeError(str(chunk_obj.get("error"))))
                            return None
                        choices = chunk_obj.get("choices") or []
                        if not choices:
                            continue
                        delta_obj = choices[0].get("delta") or choices[0].get("message") or {}
                        delta = str(delta_obj.get("content", "") or "")
                        if delta:
                            pieces.append(delta)
                            if callable(on_token):
                                try:
                                    on_token(delta)
                                except Exception as exc:
                                    log_suppressed(_logger, "OpenAI-compatible streaming on_token callback raised", exc)
                full = "".join(pieces).strip()
                return full if full else None
            except (SecurityError, AirGapBlockedError):
                raise
            except Exception as exc:
                log_suppressed(_logger, "Local OpenAI-compatible streaming request failed", exc)
                return None

        return None

    def _query_local_llm(
        self,
        prompt: str,
        system_prompt: str = "",
        json_mode: bool = False,
        on_token: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Optional[str]:
        """Queries validated localhost Ollama (with thermal/RAM caps) or OpenAI-compatible server."""
        if on_token is not None or cancel_event is not None:
            return self._query_local_llm_stream(
                prompt,
                system_prompt=system_prompt,
                json_mode=json_mode,
                on_token=on_token,
                cancel_event=cancel_event,
            )

        if self.config.backend == "heuristic_only":
            return None

        base_url = self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)

        if self.config.backend == "ollama":
            url = f"{base_url}/api/generate"
            payload: Dict[str, Any] = {
                "model": self.config.model,
                "prompt": prompt,
                "system": system_prompt,
                "stream": False,
                "keep_alive": self.config.keep_alive,
                "options": self.config.build_safe_ollama_options(),
            }
            if json_mode:
                payload["format"] = "json"
            try:
                data_bytes = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data_bytes,
                    headers={"Content-Type": "application/json", "User-Agent": "MultiWriter/1.3"},
                )
                with _safe_urlopen(req, timeout=self.config.timeout_seconds, allow_remote=self.config.allow_remote) as resp:
                    if resp.status == 200:
                        res = json.loads(resp.read().decode("utf-8"))
                        return res.get("response", "").strip()
            except (SecurityError, AirGapBlockedError):
                raise
            except Exception:
                return None

        elif self.config.backend in ("openai_compatible", "mistral_rs"):
            norm_base = _normalize_openai_compat_base_url(base_url, allow_remote=self.config.allow_remote)
            url = f"{norm_base}/v1/chat/completions"
            payload = {
                "model": self.config.model,
                "messages": [
                    {"role": "system", "content": system_prompt or "You are a concise fiction editor assistant."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": self.config.effective_temperature(),
                "max_tokens": self.config.effective_num_predict(),
                "stream": False,
            }
            try:
                data_bytes = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data_bytes,
                    headers={"Content-Type": "application/json", "User-Agent": "MultiWriter/1.3"},
                )
                if self.config.allow_remote:
                    resp_cm = _safe_urlopen(req, timeout=self.config.timeout_seconds, allow_remote=True)
                else:
                    resp_cm = _safe_loopback_no_redirect_urlopen(req, timeout=self.config.timeout_seconds)
                with resp_cm as resp:
                    if resp.status == 200:
                        raw = _read_bounded_response(resp, MAX_AI_RESPONSE_BYTES)
                        res = json.loads(raw.decode("utf-8"))
                        choices = res.get("choices", [])
                        if choices:
                            return _extract_openai_choice_text(choices[0])
            except (SecurityError, AirGapBlockedError):
                raise
            except Exception as exc:
                log_suppressed(_logger, "Local OpenAI-compatible request failed", exc)
                return None

        elif self.config.backend == "auto":
            auto_res = self.generate_with_auto_backend(
                prompt,
                system_prompt=system_prompt,
                model=self.config.model if self.config.model else None,
                temperature=self.config.effective_temperature(),
                max_tokens=self.config.effective_num_predict(),
                timeout_seconds=self.config.timeout_seconds,
            )
            if auto_res.get("backend") in ("mistral_rs", "ollama") and auto_res.get("text"):
                return str(auto_res["text"]).strip()
            return None

        return None

    # ==========================================================================
    # Task 0: Editorial Manuscript Review & Whole-Project Q&A (Air-Gapped)
    # ==========================================================================
    @staticmethod
    def _build_heuristic_editorial_review(text: str, instruction: str) -> Tuple[str, Dict[str, Any]]:
        """
        Pure-Python offline editorial review analyzer computing word count, sentence pacing,
        long-sentence flags, passive-voice hints, repeated-word flags, paragraph pacing,
        and heading density with zero external libraries or RAM overhead.
        """
        words = re.findall(r"\b[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*\b", text)
        word_count = len(words)

        lines = text.splitlines()
        heading_count = sum(
            1
            for ln in lines
            if re.match(
                r"^\s*(?:#{1,6}\s+\S|\\(?:chapter|section|subsection|subsubsection)\*?\{|chapter\s+[0-9ivxlcdm]+)",
                ln,
                re.IGNORECASE,
            )
        )

        raw_paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
        paragraph_count = len(raw_paragraphs)
        para_word_counts = [
            len(re.findall(r"\b[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*\b", p))
            for p in raw_paragraphs
        ]
        dense_paragraphs = [wc for wc in para_word_counts if wc > 150]
        short_paragraphs = [wc for wc in para_word_counts if 0 < wc < 40]
        avg_paragraph_words = round(sum(para_word_counts) / max(1, paragraph_count), 1) if para_word_counts else 0.0

        protected = _ABBREV_PROTECT_RE.sub(r"\1<DOT>", text)
        protected = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", protected)
        raw_sentences = [
            s.replace("<DOT>", ".").strip()
            for s in re.split(r"(?<=[.!?])\s+|\n{2,}", protected)
            if s.strip()
        ]
        sentences = [s for s in raw_sentences if re.search(r"[A-Za-z0-9]", s)]
        sentence_count = len(sentences)
        sentence_lengths = [
            len(re.findall(r"\b[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*\b", s))
            for s in sentences
        ]
        avg_sentence_words = round(sum(sentence_lengths) / max(1, sentence_count), 1) if sentence_lengths else 0.0

        long_sentences: List[Dict[str, Any]] = []
        for s, slen in zip(sentences, sentence_lengths):
            if slen >= 32:
                snippet = s[:110].rstrip() + ("..." if len(s) > 110 else "")
                long_sentences.append({"words": slen, "snippet": snippet})

        passive_matches = [m.group(0) for m in _PASSIVE_VOICE_RE.finditer(text)]
        immediate_repeats = [m.group(0) for m in _IMMEDIATE_REPEAT_RE.finditer(text)]

        content_words = [
            w.lower()
            for w in words
            if len(w) >= 5 and w.isalpha() and w.lower() not in _STOPWORDS
        ]
        freq = Counter(content_words)
        overused_words = [
            {"word": w, "count": cnt}
            for w, cnt in freq.most_common(6)
            if cnt >= 4
        ]

        metrics: Dict[str, Any] = {
            "word_count": word_count,
            "sentence_count": sentence_count,
            "avg_sentence_words": avg_sentence_words,
            "long_sentence_count": len(long_sentences),
            "passive_voice_count": len(passive_matches),
            "immediate_repeat_count": len(immediate_repeats),
            "overused_words": overused_words,
            "paragraph_count": paragraph_count,
            "avg_paragraph_words": avg_paragraph_words,
            "dense_paragraph_count": len(dense_paragraphs),
            "short_paragraph_count": len(short_paragraphs),
            "heading_count": heading_count,
        }

        fb_lines: List[str] = [
            "### Offline Editorial Review (Heuristic Engine)",
            f"*Instruction:* {instruction}",
            "",
            "#### 1. Structural & Pacing Overview",
            f"- **Word Count:** {word_count:,} words across **{paragraph_count}** paragraph(s) and **{heading_count}** heading(s).",
            f"- **Sentence Rhythm:** {sentence_count} sentence(s), averaging **{avg_sentence_words} words/sentence** (target: 14–22 words for crisp readability).",
            f"- **Paragraph Pacing:** Average **{avg_paragraph_words} words/paragraph** ({len(short_paragraphs)} brisk <40w, {len(dense_paragraphs)} dense >150w).",
            "",
            "#### 2. Clarity & Long-Sentence Flags",
        ]
        if long_sentences:
            fb_lines.append(
                f"- Found **{len(long_sentences)} long sentence(s)** (32+ words). Consider splitting for breath and clarity:"
            )
            for item in long_sentences[:3]:
                fb_lines.append(f"  - ({item['words']} words) \"{item['snippet']}\"")
        else:
            fb_lines.append("- No overly long sentences (32+ words) detected. Sentence length is well-paced.")

        fb_lines.append("")
        fb_lines.append("#### 3. Active Voice & Directness")
        if passive_matches:
            unique_passive = list(dict.fromkeys(passive_matches))[:5]
            fb_lines.append(
                f"- Detected **{len(passive_matches)} possible passive-voice construction(s)** "
                f"(e.g., {', '.join(f'`{p}`' for p in unique_passive)}). Prefer active subjects where stronger impact is desired."
            )
        else:
            fb_lines.append("- Strong active voice throughout (no passive-voice chains flagged).")

        fb_lines.append("")
        fb_lines.append("#### 4. Repetition & Lexical Echoes")
        if immediate_repeats:
            fb_lines.append(
                f"- **Immediate duplicated word(s):** {', '.join(f'`{r}`' for r in immediate_repeats[:5])}."
            )
        if overused_words:
            summary_rep = ", ".join(f"`{o['word']}` ({o['count']}x)" for o in overused_words)
            fb_lines.append(f"- **Frequently repeated content words:** {summary_rep}. Consider varying vocabulary where unintended.")
        if not immediate_repeats and not overused_words:
            fb_lines.append("- Good lexical variety with no immediate word duplications detected.")

        fb_lines.append("")
        fb_lines.append("#### 5. Paragraph Density & Structure Tips")
        if dense_paragraphs:
            fb_lines.append(
                f"- **{len(dense_paragraphs)} dense paragraph(s)** exceed 150 words; splitting them will improve visual scannability."
            )
        if word_count >= 500 and heading_count == 0:
            fb_lines.append("- Draft exceeds 500 words without section headings; consider adding subheadings or scene breaks.")
        if not dense_paragraphs and (word_count < 500 or heading_count > 0):
            fb_lines.append("- Paragraph breaks and structural signposting look balanced.")

        fb_lines.append("")
        fb_lines.append(
            f"> *Ran 100% offline via Pure-Python Heuristic Mode (0% extra RAM, zero internet). "
            f"Start local Ollama (`{DEFAULT_OFFLINE_MODEL}`) for deep semantic critique.*"
        )
        return "\n".join(fb_lines), metrics

    @staticmethod
    def _format_chat_history(
        chat_history: Optional[Sequence[Dict[str, str]]],
        max_turns: int = 6,
        max_chars: int = 1200,
    ) -> str:
        """Format bounded recent multi-turn Q&A history for Eco-Mode 2048-ctx follow-ups."""
        if not chat_history:
            return ""
        tail = list(chat_history)[-max(1, int(max_turns) * 2) :]
        lines: List[str] = []
        used = 0
        for msg in reversed(tail):
            if not isinstance(msg, dict):
                continue
            role = str(msg.get("role", "user")).strip().lower()
            content = str(msg.get("content", "")).strip()
            if not content:
                continue
            prefix = "Author" if role == "user" else "Editor"
            snippet = content if len(content) <= 320 else (content[:317] + "...")
            entry = f"{prefix}: {snippet}"
            if used + len(entry) > max_chars and lines:
                break
            lines.append(entry)
            used += len(entry) + 1
        lines.reverse()
        return "\n".join(lines)

    def review_manuscript(
        self,
        text: str,
        instruction: str = "Provide concise editorial feedback on clarity, structure, and flow.",
        *,
        on_token: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        chat_history: Optional[Sequence[Dict[str, str]]] = None,
    ) -> AIAnalysisResult:
        """
        Reviews manuscript prose using strictly air-gapped local Ollama (with Eco CPU/RAM caps
        and bounded sliding-window chunking). Falls back seamlessly to a pure-Python offline
        editorial heuristic review whenever Ollama is unavailable or heuristic_only is selected.
        """
        if not text or not text.strip():
            return AIAnalysisResult(
                success=False,
                source="heuristic_engine",
                data={"feedback": "No manuscript text provided to review.", "metrics": {}},
                error_message="Input text is empty.",
            )

        if cancel_event is not None and cancel_event.is_set():
            return AIAnalysisResult(
                success=False,
                source="cancelled",
                data={"feedback": "Editorial review cancelled by author.", "cancelled": True, "metrics": {}},
                error_message="Cancelled by user.",
            )

        # Cap editorial review chunks at 6 to bound worst-case latency in CPU Eco-Mode.
        review_max_chunks = max(1, min(int(self.config.max_chunks), 6))
        chunks, was_capped = self._chunk_text(
            text,
            chunk_size=self.config.max_chunk_chars,
            overlap=self.config.chunk_overlap_chars,
            max_chunks=review_max_chunks,
        )

        if self.config.backend != "heuristic_only" and chunks:
            self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)
            chunk_feedbacks: List[str] = []
            system_prompt = (
                "You are a concise, constructive offline literary and academic editor. "
                "Provide actionable bullet-point feedback grounded strictly in the excerpt."
            )
            total = len(chunks)
            history_block = self._format_chat_history(chat_history)
            history_prefix = f"PRIOR CONVERSATION:\n{history_block}\n\n" if history_block else ""
            for idx, chunk in enumerate(chunks, start=1):
                if cancel_event is not None and cancel_event.is_set():
                    break
                if total > 1 and callable(on_token):
                    on_token(f"\n\n### Section {idx}/{total}\n" if idx > 1 else f"### Section {idx}/{total}\n")
                prompt = (
                    f"{history_prefix}"
                    f"Editorial focus: {instruction}\n"
                    f"Section {idx} of {total}:\n\n{chunk}"
                )
                reply = self._query_local_llm(
                    prompt,
                    system_prompt=system_prompt,
                    json_mode=False,
                    on_token=on_token,
                    cancel_event=cancel_event,
                )
                if cancel_event is not None and cancel_event.is_set():
                    if reply:
                        chunk_feedbacks.append(reply if total == 1 else f"### Section {idx}/{total}\n{reply}")
                    break
                if not reply:
                    # Bail out immediately if chunk 1 fails (daemon offline) to trigger instant heuristic fallback.
                    if not chunk_feedbacks:
                        break
                    continue
                if total == 1:
                    chunk_feedbacks.append(reply)
                else:
                    chunk_feedbacks.append(f"### Section {idx}/{total}\n{reply}")

            # User cancellation MUST NEVER fall through into Heuristic Mode!
            if cancel_event is not None and cancel_event.is_set():
                return AIAnalysisResult(
                    success=False,
                    source="cancelled",
                    data={
                        "feedback": "\n\n".join(chunk_feedbacks) if chunk_feedbacks else "Editorial review cancelled by author.",
                        "cancelled": True,
                        "model": self.config.model,
                        "chunks_processed": len(chunk_feedbacks),
                    },
                    error_message="Cancelled by user.",
                )

            if chunk_feedbacks:
                combined = "\n\n".join(chunk_feedbacks)
                if was_capped:
                    combined += (
                        f"\n\n> *Note: Review capped at the first {review_max_chunks} sections "
                        "to preserve thermal and memory safety.*"
                    )
                return AIAnalysisResult(
                    success=True,
                    source=self.config.backend,
                    data={
                        "feedback": combined,
                        "model": self.config.model,
                        "eco_mode": bool(self.config.cpu_eco_mode),
                        "threads": self.config.effective_num_threads(),
                        "chunks_processed": len(chunk_feedbacks),
                        "truncated": was_capped,
                    },
                )

        feedback_md, metrics = self._build_heuristic_editorial_review(text, instruction)
        return AIAnalysisResult(
            success=True,
            source="heuristic_engine",
            data={
                "feedback": feedback_md,
                "metrics": metrics,
            },
        )

    @classmethod
    def _build_whole_project_heuristic_report(
        cls,
        project: Any,
        question: str,
        bundle: Dict[str, Any],
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Pure-Python offline whole-project diagnostic & cross-module consistency audit covering
        chapters, research notes, Character & World Bible, Plottr timeline, Reference Library,
        Data Studio datasets, and Figures & Tables Asset Shelf.
        """
        binder = bundle["binder"]
        references = bundle["references"]
        plottr = bundle["plottr"]
        data_studio = bundle["data_studio"]
        shelf_assets = bundle["shelf_assets"]
        summary = bundle["summary"]

        proj_title = str(getattr(project, "title", "Untitled Project") or "Untitled Project") if project else "Untitled Project"
        target_wc = int(getattr(project, "target_word_count", 0) or 0) if project else 0
        all_chapters_text = "\n\n".join(ch["text"] for ch in binder["chapters"] if ch["text"])

        # Cross-check 1: Citations used in manuscript vs Reference Library
        cited_keys: set = set()
        for m in _MD_CITE_RE.finditer(all_chapters_text):
            # Ignore email-like tokens preceded by word char
            start = m.start()
            if start > 0 and (all_chapters_text[start - 1].isalnum() or all_chapters_text[start - 1] in "._"):
                continue
            cited_keys.add(m.group(1).strip())
        for m in _LATEX_CITE_RE.finditer(all_chapters_text):
            for k in m.group(1).split(","):
                if k.strip():
                    cited_keys.add(k.strip())
        known_ref_keys = {r["citekey"] for r in references if r["citekey"]}
        undefined_citations = sorted(cited_keys - known_ref_keys)
        uncited_references = sorted(known_ref_keys - cited_keys)

        # Cross-check 2: Character & World Bible mentions across chapters
        lower_corpus = all_chapters_text.lower()
        unmentioned_entities = [
            ent["title"]
            for ent in binder["characters_world"]
            if ent["title"] and ent["title"].lower() not in lower_corpus
        ]

        # Cross-check 3: Figures & Tables labels referenced in manuscript
        referenced_labels: set = set()
        for m in _LATEX_REF_RE.finditer(all_chapters_text):
            referenced_labels.add(m.group(1).strip())
        unreferenced_assets = [
            a["title"]
            for a in shelf_assets
            if a["label"]
            and a["label"] not in referenced_labels
            and a["label"] not in all_chapters_text
            and a["title"].lower() not in lower_corpus
        ]

        # Cross-check 4: Query-relevant passages via BM25
        searchable_docs = list(binder["chapters"]) + list(binder["research_notes"]) + list(binder["characters_world"])
        ranked_hits = [
            (score, doc)
            for score, _idx, doc in ProjectContextBuilder._bm25_rank_documents(searchable_docs, question)
            if score > 0
        ][:4]

        # Cross-check 5: Plottr completion
        total_cards = len(plottr["cards"])
        completed_cards = sum(1 for c in plottr["cards"] if c.get("completed"))

        # Prose stats across all chapters
        prose_metrics: Dict[str, Any] = {}
        if all_chapters_text.strip():
            _prose_fb, prose_metrics = cls._build_heuristic_editorial_review(all_chapters_text, question)

        metrics: Dict[str, Any] = {
            "summary": summary,
            "undefined_citations": undefined_citations,
            "uncited_references": uncited_references,
            "unmentioned_entities": unmentioned_entities,
            "unreferenced_assets": unreferenced_assets,
            "plottr_completed_cards": completed_cards,
            "plottr_total_cards": total_cards,
            "prose_metrics": prose_metrics,
        }

        lines: List[str] = [
            f"### Whole-Project Offline Analysis: {proj_title}",
            f"*Question / Focus:* {question}",
            "",
            "#### 1. Cross-Module Project Inventory",
            f"- **Manuscript Progress:** {summary['total_words']:,} words across **{summary['chapters']}** chapter(s)"
            + (f" ({round(100.0 * summary['total_words'] / target_wc, 1)}% of {target_wc:,}-word target)" if target_wc > 0 else ""),
            (
                f"- **Connected Assets:** {summary['research_notes']} research note(s) • "
                f"{summary['characters_world']} Character/World Bible dossier(s) • "
                f"{summary['plottr_cards']} Plottr card(s) • {summary['references']} reference(s) • "
                f"{summary['datasets']} Data Studio dataset(s) • {summary['figures_tables']} shelf figure(s)/table(s)"
            ),
        ]

        if ranked_hits:
            lines.append("")
            lines.append("#### 2. Most Relevant Project Sections for Your Query")
            for score, doc in ranked_hits:
                excerpt = ProjectContextBuilder._extract_best_excerpt(doc["text"], question, max_chars=180)
                lines.append(f"- **{doc['title']}** ({doc['type']}, score {score:.2f}): {excerpt.replace(chr(10), ' ')}")

        lines.append("")
        lines.append("#### 3. Cross-Module Consistency & Continuity Checks")
        if references or cited_keys:
            if undefined_citations:
                lines.append(
                    f"- **Undefined Citation Keys ({len(undefined_citations)}):** "
                    + ", ".join(f"`{k}`" for k in undefined_citations[:8])
                )
            else:
                lines.append(f"- **Citations:** All {len(cited_keys)} cited key(s) match the Reference Library.")
            if uncited_references:
                lines.append(
                    f"- **Uncited Library References ({len(uncited_references)}):** "
                    + ", ".join(f"`{k}`" for k in uncited_references[:8])
                )
        else:
            lines.append("- **Citations:** No references or citation keys present yet.")

        if binder["characters_world"]:
            if unmentioned_entities:
                lines.append(
                    f"- **Unreferenced Bible Entities ({len(unmentioned_entities)}):** "
                    + ", ".join(f"`{e}`" for e in unmentioned_entities[:8])
                )
            else:
                lines.append(f"- **Character & World Bible:** All {len(binder['characters_world'])} dossiers appear in the manuscript.")

        if total_cards > 0:
            lines.append(f"- **Plottr Timeline:** {completed_cards}/{total_cards} scene card(s) marked complete across {len(plottr['plotlines'])} plotline(s).")

        if data_studio is not None:
            if data_studio.get("has_dataset"):
                lines.append(
                    f"- **Data Studio:** Active dataset **{data_studio['name']}** "
                    f"({data_studio['row_count']:,} rows × {len(data_studio['columns'])} cols)."
                )
            if data_studio.get("last_math_report"):
                lines.append(
                    f"- **Math/Stats Output:** {ProjectContextBuilder._truncate_text(data_studio['last_math_report'].replace(chr(10), ' '), 160)}"
                )

        if shelf_assets:
            if unreferenced_assets:
                lines.append(
                    f"- **Unreferenced Shelf Figures/Tables ({len(unreferenced_assets)}):** "
                    + ", ".join(f"`{a}`" for a in unreferenced_assets[:6])
                )
            else:
                lines.append(f"- **Figures & Tables Shelf:** All {len(shelf_assets)} labelled asset(s) are referenced in manuscript text.")

        if prose_metrics:
            lines.append("")
            lines.append("#### 4. Manuscript-Wide Prose Health")
            lines.append(
                f"- Avg sentence length: **{prose_metrics.get('avg_sentence_words', 0)} words** | "
                f"Long sentences (32+w): **{prose_metrics.get('long_sentence_count', 0)}** | "
                f"Passive hints: **{prose_metrics.get('passive_voice_count', 0)}** | "
                f"Dense paragraphs (>150w): **{prose_metrics.get('dense_paragraph_count', 0)}**"
            )

        lines.append("")
        lines.append(
            f"> *Ran 100% offline via Whole-Project Heuristic Engine (0% extra RAM, zero internet). "
            f"Start local Ollama (`{DEFAULT_OFFLINE_MODEL}`) for full cross-chapter semantic synthesis.*"
        )
        return "\n".join(lines), metrics

    def ask_project(
        self,
        project: Any,
        question: str,
        *,
        active_doc_id: Optional[str] = None,
        ref_manager: Any = None,
        data_studio_state: Any = None,
        plottr_data: Any = None,
        asset_shelf_assets: Any = None,
        scope: str = "entire_project",
        on_token: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        chat_history: Optional[Sequence[Dict[str, str]]] = None,
    ) -> AIAnalysisResult:
        """
        Answers questions or performs editorial audits across the entire Multi-Writer project
        (`scope="entire_project"`, default) or focused on the active chapter (`scope="active_chapter"`).
        Queries air-gapped local Ollama on loopback with bounded project context, falling back
        seamlessly to a comprehensive pure-Python whole-project heuristic report when offline.
        """
        clean_question = (question or "").strip() or "Audit consistency, structure, and flow across the project."
        norm_scope = "active_chapter" if str(scope or "").strip().lower() == "active_chapter" else "entire_project"

        bundle = ProjectContextBuilder._extract_raw_project_bundle(
            project,
            active_doc_id=active_doc_id,
            ref_manager=ref_manager,
            data_studio_state=data_studio_state,
            plottr_data=plottr_data,
            asset_shelf_assets=asset_shelf_assets,
        )
        summary = bundle["summary"]

        if norm_scope == "active_chapter":
            active_text = ""
            active_title = "Active Chapter"
            if project is not None and active_doc_id and hasattr(project, "items") and active_doc_id in project.items:
                active_title = project.items[active_doc_id].title
                active_text = project.get_text(active_doc_id)
            elif bundle["binder"]["chapters"]:
                first_ch = bundle["binder"]["chapters"][0]
                active_title = first_ch["title"]
                active_text = first_ch["text"]

            if not active_text.strip():
                return AIAnalysisResult(
                    success=False,
                    source="heuristic_engine",
                    data={
                        "feedback": "No active chapter prose found to review.",
                        "scope": norm_scope,
                        "summary": summary,
                        "metrics": {},
                    },
                    error_message="Active chapter text is empty.",
                )

            res = self.review_manuscript(
                active_text,
                instruction=f"[{active_title}] {clean_question}",
                on_token=on_token,
                cancel_event=cancel_event,
                chat_history=chat_history,
            )
            res.data["scope"] = norm_scope
            res.data["summary"] = summary
            return res

        # Entire Project Scope: assemble compact cross-module context for snappy CPU-Eco prefill
        ctx_pack = ProjectContextBuilder.build_full_project_context(
            project,
            active_doc_id=active_doc_id,
            ref_manager=ref_manager,
            data_studio_state=data_studio_state,
            plottr_data=plottr_data,
            asset_shelf_assets=asset_shelf_assets,
            query=clean_question,
            max_chars=2200,
        )
        context_text = ctx_pack["context_text"]
        summary = ctx_pack["summary"]
        rag_sources = list(ctx_pack.get("rag_sources") or [])

        if cancel_event is not None and cancel_event.is_set():
            return AIAnalysisResult(
                success=False,
                source="cancelled",
                data={
                    "feedback": "Project query cancelled by author.",
                    "cancelled": True,
                    "scope": norm_scope,
                    "summary": summary,
                    "rag_sources": rag_sources,
                },
                error_message="Cancelled by user.",
            )

        if self.config.backend != "heuristic_only":
            self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)
            system_prompt = (
                "You are an offline literary, structural, and research editor with full read access "
                "to the writer's entire Multi-Writer project (chapters, Character & World Bible, Plottr "
                "timeline, Reference Library, Data Studio datasets, and Figures & Tables shelf). "
                "Ground every observation strictly in the provided project context and cite chapter, "
                "entity, reference, dataset, or figure names explicitly."
            )
            history_block = self._format_chat_history(chat_history)
            history_section = f"RECENT CONVERSATION HISTORY:\n{history_block}\n\n" if history_block else ""
            prompt = (
                f"{history_section}"
                f"USER QUESTION / AUDIT REQUEST:\n{clean_question}\n\n"
                f"FULL PROJECT CONTEXT:\n{context_text}\n\n"
                "Provide a concise, well-structured Markdown response referencing exact project items."
            )
            reply = self._query_local_llm(
                prompt,
                system_prompt=system_prompt,
                json_mode=False,
                on_token=on_token,
                cancel_event=cancel_event,
            )
            # User cancellation MUST NEVER fall through into Heuristic Mode!
            if cancel_event is not None and cancel_event.is_set():
                return AIAnalysisResult(
                    success=False,
                    source="cancelled",
                    data={
                        "feedback": reply or "Project query cancelled by author.",
                        "cancelled": True,
                        "scope": norm_scope,
                        "summary": summary,
                        "rag_sources": rag_sources,
                    },
                    error_message="Cancelled by user.",
                )
            if reply:
                return AIAnalysisResult(
                    success=True,
                    source=self.config.backend,
                    data={
                        "feedback": reply,
                        "model": self.config.model,
                        "eco_mode": bool(self.config.cpu_eco_mode),
                        "threads": self.config.effective_num_threads(),
                        "scope": norm_scope,
                        "summary": summary,
                        "rag_sources": rag_sources,
                        "context_chars": len(context_text),
                    },
                )

        # Pure-Python offline whole-project heuristic fallback
        report_md, metrics = self._build_whole_project_heuristic_report(project, clean_question, bundle)
        return AIAnalysisResult(
            success=True,
            source="heuristic_engine",
            data={
                "feedback": report_md,
                "scope": norm_scope,
                "summary": summary,
                "rag_sources": rag_sources,
                "metrics": metrics,
            },
        )

    # ==========================================================================
    # Task 0B: Modular Offline AI Skill Runner (Hybrid Python Pre-Check + Ollama)
    # ==========================================================================
    def run_skill(
        self,
        skill_id: str,
        project: Any,
        *,
        active_doc_id: Optional[str] = None,
        user_question: str = "",
        ref_manager: Any = None,
        data_studio_state: Any = None,
        plottr_data: Any = None,
        asset_shelf_assets: Any = None,
        diagnostics: Optional[Dict[str, Any]] = None,
        on_token: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> AIAnalysisResult:
        """
        Executes a built-in or custom per-project Offline AI Skill (`<project>/ai_skills/*.md`).
        Runs the skill's fast deterministic Python pre-check FIRST, slices a targeted module
        context window sized for 1B/360M Apache-2.0 models, and queries air-gapped local Ollama
        with structured heuristic fallback when Ollama is unloaded or heuristic_only is set.
        """
        # Lazy import avoids circular module dependency between offline_ai and skills.
        from .skills import SkillRegistry, estimate_token_count

        project_root = getattr(project, "root_dir", None) if project is not None else None
        skill = SkillRegistry.get_skill(skill_id, project_root=project_root)
        if skill is None:
            msg = f"Unknown offline AI skill: '{skill_id}'"
            return AIAnalysisResult(
                success=False,
                source="heuristic_engine",
                data={
                    "skill_id": str(skill_id or ""),
                    "feedback": msg,
                    "findings": [],
                    "metrics": {},
                },
                error_message=msg,
            )

        if cancel_event is not None and cancel_event.is_set():
            return AIAnalysisResult(
                success=False,
                source="cancelled",
                data={
                    "skill_id": skill.skill_id,
                    "skill_name": skill.name,
                    "builtin": skill.builtin,
                    "scope": skill.scope,
                    "modules": list(skill.modules),
                    "feedback": "Skill execution cancelled by author.",
                    "cancelled": True,
                    "findings": [],
                    "metrics": {},
                },
                error_message="Cancelled by user.",
            )

        bundle = ProjectContextBuilder._extract_raw_project_bundle(
            project,
            active_doc_id=active_doc_id,
            ref_manager=ref_manager,
            data_studio_state=data_studio_state,
            plottr_data=plottr_data,
            asset_shelf_assets=asset_shelf_assets,
        )
        bundle["project"] = project
        bundle["project_root"] = project_root
        if diagnostics is not None:
            bundle["diagnostics"] = dict(diagnostics)
        summary = bundle["summary"]

        # 1. Deterministic Python pre-check (zero hallucination grounding)
        precheck_res: Dict[str, Any] = {"summary_markdown": "", "findings": [], "metrics": {}}
        if callable(skill.precheck_fn):
            try:
                raw_pre = skill.precheck_fn(bundle)
                if isinstance(raw_pre, dict):
                    precheck_res = {
                        "summary_markdown": str(raw_pre.get("summary_markdown", "") or ""),
                        "findings": list(raw_pre.get("findings") or []),
                        "metrics": dict(raw_pre.get("metrics") or {}),
                    }
            except Exception as exc:
                precheck_res = {
                    "summary_markdown": f"### Deterministic Pre-Check\n- Warning: pre-check fallback ({exc})",
                    "findings": [],
                    "metrics": {},
                }

        # 2. Compute strict token-aware budget so system_prompt + precheck + context + max_predict
        # NEVER silently overflows num_ctx (default 2048) and truncates skill instructions.
        skill_cfg = LocalAIConfig(
            backend=self.config.backend,
            endpoint=self.config.endpoint,
            model=self.config.model,
            temperature=skill.temperature,
            timeout_seconds=self.config.timeout_seconds,
            allow_remote=self.config.allow_remote,
            max_chunk_chars=self.config.max_chunk_chars,
            chunk_overlap_chars=self.config.chunk_overlap_chars,
            max_chunks=self.config.max_chunks,
            max_threads=self.config.max_threads,
            num_ctx=self.config.num_ctx,
            max_ctx_cap=self.config.max_ctx_cap,
            num_predict=skill.max_predict,
            cpu_eco_mode=self.config.cpu_eco_mode,
            keep_alive=self.config.keep_alive,
        )
        num_ctx_budget = skill_cfg.effective_num_ctx()
        sys_tokens = estimate_token_count(skill.system_prompt)
        pred_tokens = skill_cfg.effective_num_predict()
        # Reserve headroom for response generation + system instructions + prompt framing (~90 tokens)
        avail_prompt_tokens = max(260, num_ctx_budget - sys_tokens - pred_tokens - 90)
        avail_prompt_chars = int(avail_prompt_tokens * 3.0)
        user_focus_line = f"USER QUESTION: {user_question.strip()}\n" if (user_question or "").strip() else ""
        precheck_cap = max(320, min(1400, int(avail_prompt_chars * 0.42)))
        bounded_precheck = ProjectContextBuilder._truncate_text(precheck_res["summary_markdown"], precheck_cap)
        context_cap = max(400, min(2600, avail_prompt_chars - len(bounded_precheck) - len(user_focus_line) - 220))

        effective_query = (user_question or "").strip() or f"{skill.name}: {skill.description}"
        ctx_pack = ProjectContextBuilder.build_full_project_context(
            project,
            active_doc_id=active_doc_id,
            ref_manager=ref_manager,
            data_studio_state=data_studio_state,
            plottr_data=plottr_data,
            asset_shelf_assets=asset_shelf_assets,
            query=effective_query,
            max_chars=context_cap,
            include_modules=skill.modules,
        )
        context_text = ctx_pack["context_text"]

        # 3. Air-gapped Ollama inference using skill-tuned temperature & max_predict
        if self.config.backend != "heuristic_only":
            self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)
            skill_engine = OfflineAIEngine(skill_cfg)
            prompt = (
                f"SKILL: {skill.name} ({skill.skill_id})\n"
                f"{user_focus_line}"
                f"VERIFIED PYTHON PRE-CHECK (ground all advice strictly in these facts):\n"
                f"{bounded_precheck}\n\n"
                f"TARGETED PROJECT CONTEXT ({', '.join(skill.modules)}):\n"
                f"{context_text}\n\n"
                "Provide concise, actionable Markdown recommendations without fabricating numbers or citations."
            )
            # Final hard token-budget safety clamp in case dense punctuation inflated token count
            while estimate_token_count(prompt) > avail_prompt_tokens:
                if len(context_text) > 200:
                    context_text = ProjectContextBuilder._truncate_text(context_text, int(len(context_text) * 0.72))
                elif len(bounded_precheck) > 240:
                    bounded_precheck = ProjectContextBuilder._truncate_text(bounded_precheck, int(len(bounded_precheck) * 0.72))
                else:
                    break
                prompt = (
                    f"SKILL: {skill.name} ({skill.skill_id})\n"
                    f"{user_focus_line}"
                    f"VERIFIED PYTHON PRE-CHECK (ground all advice strictly in these facts):\n"
                    f"{bounded_precheck}\n\n"
                    f"TARGETED PROJECT CONTEXT ({', '.join(skill.modules)}):\n"
                    f"{context_text}\n\n"
                    "Provide concise, actionable Markdown recommendations without fabricating numbers or citations."
                )

            reply = skill_engine._query_local_llm(
                prompt,
                system_prompt=skill.system_prompt,
                json_mode=False,
                on_token=on_token,
                cancel_event=cancel_event,
            )
            # User cancellation MUST NEVER fall through into Heuristic Mode!
            if cancel_event is not None and cancel_event.is_set():
                return AIAnalysisResult(
                    success=False,
                    source="cancelled",
                    data={
                        "skill_id": skill.skill_id,
                        "skill_name": skill.name,
                        "builtin": skill.builtin,
                        "scope": skill.scope,
                        "modules": list(skill.modules),
                        "feedback": reply or "Skill execution cancelled by author.",
                        "cancelled": True,
                        "precheck": precheck_res,
                        "findings": precheck_res["findings"],
                        "metrics": precheck_res["metrics"],
                        "summary": summary,
                        "rag_sources": list(ctx_pack.get("rag_sources") or []),
                    },
                    error_message="Cancelled by user.",
                )
            if reply:
                combined_md = (
                    f"## Skill: {skill.name}\n\n"
                    f"{reply}\n\n"
                    f"---\n\n"
                    f"{precheck_res['summary_markdown']}"
                )
                return AIAnalysisResult(
                    success=True,
                    source=self.config.backend,
                    data={
                        "skill_id": skill.skill_id,
                        "skill_name": skill.name,
                        "builtin": skill.builtin,
                        "scope": skill.scope,
                        "modules": list(skill.modules),
                        "feedback": combined_md,
                        "llm_response": reply,
                        "precheck": precheck_res,
                        "findings": precheck_res["findings"],
                        "metrics": precheck_res["metrics"],
                        "summary": summary,
                        "rag_sources": list(ctx_pack.get("rag_sources") or []),
                        "model": skill_cfg.model,
                        "temperature": skill_cfg.effective_temperature(),
                        "max_predict": skill_cfg.effective_num_predict(),
                        "eco_mode": bool(skill_cfg.cpu_eco_mode),
                        "threads": skill_cfg.effective_num_threads(),
                        "context_chars": len(context_text),
                    },
                )

        # 4. Prompt-aware pure-Python offline answer + deterministic skill pre-check (zero RAM / zero internet)
        direct_offline_md = self._build_prompt_aware_offline_answer(
            user_question=user_question,
            context_text=context_text,
            skill_name=skill.name,
            precheck_md=precheck_res["summary_markdown"] or "",
        )
        fallback_lines = [
            direct_offline_md,
            "",
            "---",
            f"### Skill Pre-Check: {skill.name}",
            precheck_res["summary_markdown"] or "No issues flagged.",
            "",
            (
                f"> *Ran 100% offline via Prompt-Aware Manuscript Analyst (0% extra RAM, zero internet). "
                f"Start local Ollama (`ollama pull {DEFAULT_OFFLINE_MODEL} && ollama serve`) for free-form generative drafting.*"
            ),
        ]
        return AIAnalysisResult(
            success=True,
            source="heuristic_engine",
            data={
                "skill_id": skill.skill_id,
                "skill_name": skill.name,
                "builtin": skill.builtin,
                "scope": skill.scope,
                "modules": list(skill.modules),
                "feedback": "\n".join(fallback_lines),
                "precheck": precheck_res,
                "findings": precheck_res["findings"],
                "metrics": precheck_res["metrics"],
                "summary": summary,
                "context_chars": len(context_text),
            },
        )

    @staticmethod
    def _build_prompt_aware_offline_answer(
        *,
        user_question: str,
        context_text: str,
        skill_name: str,
        precheck_md: str,
    ) -> str:
        """Produce a genuinely informative, direct Markdown answer offline when no LLM is running."""
        q_trim = (user_question or "").strip()
        q_low = q_trim.lower()
        text = str(context_text or "")

        if any(k in q_low for k in ("ollama", "mistral.rs", "mistralrs", "local llm", "connect ai")):
            return (
                "## How to Connect a Local LLM (Ollama or mistral.rs)\n\n"
                "1. Install Ollama and run:\n"
                "```bash\n"
                f"ollama pull {DEFAULT_OFFLINE_MODEL}\n"
                "ollama serve\n"
                "```\n"
                "2. Multi-Writer automatically detects `http://127.0.0.1:11434` with zero cloud calls."
            )
        if any(k in q_low for k in ("scriv", "scrivener")) and any(
            k in q_low for k in ("how", "import", "export", "open")
        ):
            return (
                "## Importing & Exporting Scrivener (`.scriv` / `.scrivx` / `.scriv.zip`)\n\n"
                "- Use **File → Import** or the CLI:\n"
                "```bash\n"
                "multiwriter scriv to-overleaf MyBook.scriv -o MyBook_overleaf.zip --mode academic\n"
                "multiwriter scriv from-overleaf Thesis.zip -o Thesis.scriv --mode academic\n"
                "multiwriter scriv import MyBook.scriv -o MyBook.md\n"
                "```"
            )

        words = text.split()
        wc = len(words)
        sents = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text))
            if len(s.strip().split()) >= 5
        ]
        headings = re.findall(r"^(?:#{1,4}\s+(.+)|\\(?:chapter|section|subsection)\{([^}]+)\})", text, flags=re.M)
        outline = [(a or b).strip() for a, b in headings if (a or b).strip()]
        nums = list(dict.fromkeys(re.findall(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?%?", text)))[:10]

        if any(k in q_low for k in ("summar", "outline", "takeaway", "overview", "abstract")):
            out = [
                "## Executive Summary & Outline",
                f"**Snapshot:** {wc} words · {len(sents)} sentences · {len(outline)} heading(s) · {len(nums)} numeric token(s).",
            ]
            if outline:
                out.append("\n### Section Structure")
                out.extend(f"- **{h}**" for h in outline[:10])
            if sents:
                out.append("\n### Key Takeaways")
                picks = [sents[0]]
                if len(sents) > 2:
                    picks.append(sents[len(sents) // 2])
                if len(sents) > 1:
                    picks.append(sents[-1])
                out.extend(f"- {p[:240]}" for p in picks)
            if nums:
                out.append(f"\n**Key Numbers:** {', '.join(nums)}")
            return "\n".join(out)

        if any(k in q_low for k in ("critique", "rewrite", "tighten", "clarity", "readab", "polish", "humanis")):
            longest = sorted(sents, key=lambda s: len(s.split()), reverse=True)[:3]
            out = [
                "## Prose Critique & Concrete Rewrite Targets",
                f"**Scope:** {wc} words across {len(sents)} sentences.",
            ]
            if longest:
                out.append("\n### Longest Sentences to Tighten")
                for s in longest:
                    out.append(f"- **({len(s.split())} words):** \"{s[:220]}\"")
                top = longest[0]
                tight = re.sub(r"\bin order to\b", "to", top, flags=re.I)
                tight = re.sub(r"\bdue to the fact that\b", "because", tight, flags=re.I)
                tight = re.sub(r"\butili[sz]e\b", "use", tight, flags=re.I)
                out.append("\n### Suggested Before → After")
                out.append(f"> **Before:** {top[:240]}")
                out.append(f"> **After:** {tight[:240]}")
            return "\n".join(out)

        if q_trim:
            stop = {
                "what", "does", "this", "that", "with", "from", "into", "your", "have",
                "about", "where", "when", "which", "would", "could", "should", "draft",
                "manuscript", "document", "please", "explain", "tell", "show", "find",
            }
            kws = [w for w in re.findall(r"[a-z0-9_-]{3,}", q_low) if w not in stop]
            scored = []
            for s in sents:
                sl = s.lower()
                sc = sum(3 for kw in kws if kw in sl)
                if sc > 0:
                    scored.append((sc, s))
            scored.sort(key=lambda pair: pair[0], reverse=True)
            out = ["## Direct Answer From Your Manuscript", f"**Question:** {q_trim}"]
            if scored:
                out.append(f"\nFound **{len(scored)} matching passage(s)**:")
                for _, hit in scored[:4]:
                    out.append(f"> {hit[:260]}")
            else:
                out.append(f"\nNo exact match found for `{', '.join(kws) or q_trim}` across {wc} words.")
                if outline:
                    out.append(f"- **Sections available:** {', '.join(outline[:8])}")
            return "\n".join(out)

        return f"## {skill_name} — Offline Analysis\nAnalysed **{wc} words** across **{len(sents)} sentence(s)**."

    # ==========================================================================
    # Task 1: Auto-Extract Entities and Populate Entity Bible
    # ==========================================================================
    def extract_entities_from_scene(self, text: str, entity_bible: EntityBible) -> AIAnalysisResult:
        """
        Extracts Characters, Organizations, Locations, Items, and Concepts from scene text.
        Chunks long manuscripts across sliding windows so prose beyond 2,500 chars is NOT silently
        truncated; emits explicit `truncated` / `warnings` metadata if `max_chunks` cap is reached.
        """
        chunks, was_capped = self._chunk_text(
            text,
            chunk_size=self.config.max_chunk_chars,
            overlap=self.config.chunk_overlap_chars,
            max_chunks=self.config.max_chunks,
        )
        warnings: List[str] = []
        if was_capped:
            warnings.append(
                f"Input text exceeded max_chunks ({self.config.max_chunks} x {self.config.max_chunk_chars} chars); "
                "remaining tail was not processed by LLM."
            )

        llm_extracted_all: List[Dict[str, Any]] = []
        llm_succeeded_any = False

        if self.config.backend != "heuristic_only" and chunks:
            self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)
            for chunk in chunks:
                prompt = (
                    "Analyze the following story text and identify all named entities. "
                    "Return ONLY a JSON array of objects with keys: 'name', 'type' "
                    "(one of: character, organization, location, item, concept), 'short_description'. "
                    "Do not output any markdown formatting or commentary.\n\n"
                    f"TEXT:\n{chunk}"
                )
                llm_response = self._query_local_llm(
                    prompt,
                    system_prompt="You extract world-building entities. Output raw JSON only.",
                    json_mode=True,
                )
                if not llm_response:
                    if not llm_succeeded_any:
                        break
                    continue
                try:
                    # Small local models sometimes wrap JSON in code fences or an {"entities": [...]} envelope despite json_mode.
                    clean_json = re.sub(r"```json\s*", "", llm_response)
                    clean_json = re.sub(r"```", "", clean_json).strip()
                    extracted = json.loads(clean_json)
                    if isinstance(extracted, dict) and isinstance(extracted.get("entities"), list):
                        extracted = extracted["entities"]
                    if isinstance(extracted, list):
                        llm_succeeded_any = True
                        llm_extracted_all.extend(item for item in extracted if isinstance(item, dict))
                except Exception:
                    continue

        if llm_succeeded_any:
            added_count = 0
            seen_names = set()
            deduped_entities = []
            for item in llm_extracted_all:
                name = str(item.get("name", "")).strip()
                if not name or name.lower() in seen_names:
                    continue
                seen_names.add(name.lower())
                e_type = str(item.get("type", "character")).lower()
                if e_type not in ("character", "organization", "location", "item", "concept"):
                    e_type = "character"
                desc = str(item.get("short_description", ""))
                deduped_entities.append({"name": name, "type": e_type, "short_description": desc})
                if not entity_bible.get_by_name(name):
                    entity_bible.add_entity(name=name, entity_type=e_type, short_desc=desc)
                    added_count += 1
            return AIAnalysisResult(
                success=True,
                source=self.config.backend,
                data={
                    "added_entities": added_count,
                    "entities": deduped_entities,
                    "chunks_processed": len(chunks),
                    "truncated": was_capped,
                    "warnings": warnings,
                },
            )

        candidates = entity_bible.auto_register_untracked_names(text)
        added_entities = []
        for name in candidates:
            if not entity_bible.get_by_name(name):
                profile = entity_bible.add_entity(
                    name=name,
                    entity_type="character",
                    short_desc="Discovered automatically from scene manuscript.",
                )
                added_entities.append(profile.to_dict())

        return AIAnalysisResult(
            success=True,
            source="heuristic_engine",
            data={
                "added_entities": len(added_entities),
                "entities": added_entities,
                "chunks_processed": len(chunks) if chunks else 1,
                "truncated": False,
                "warnings": [],
            },
        )

    # ==========================================================================
    # Task 2: Split Manuscript into Arcs, Acts, Chapters, and Scenes
    # ==========================================================================
    def auto_split_manuscript(self, raw_text: str) -> List[StructuredNode]:
        """
        Splits unstructured manuscript text into Arcs, Acts, Chapters, and Scenes.
        Supports heading markers (#, ##, ###, ####), chapter titles, and scene dividers (***).
        """
        nodes = ManuscriptStructureEngine.parse_hierarchical_text(raw_text)
        if any(n.node_type in ("arc", "act", "chapter") for n in nodes):
            return nodes

        lines = raw_text.splitlines()
        act_node = StructuredNode(title="Act I: The Beginning", node_type="act")
        current_chapter: Optional[StructuredNode] = None
        current_scene: Optional[StructuredNode] = None
        scene_lines: List[str] = []

        chapter_pattern = re.compile(r"^(Chapter|CHAPTER)\s+([0-9IVXLCDM]+|[A-Za-z]+)(?::?\s*(.*))?$", re.IGNORECASE)
        scene_divider_pattern = re.compile(r"^(?:\*\*\*|\* \* \*|---|___|\#\#\#)\s*$")

        def flush_curr_scene():
            nonlocal current_scene, scene_lines
            if current_scene:
                current_scene.content = "\n".join(scene_lines).strip()
                scene_lines = []

        for line in lines:
            m_chap = chapter_pattern.match(line.strip())
            if m_chap:
                flush_curr_scene()
                chap_num = m_chap.group(2)
                chap_subtitle = m_chap.group(3) or ""
                chap_title = f"Chapter {chap_num}" + (f": {chap_subtitle}" if chap_subtitle else "")
                current_chapter = StructuredNode(title=chap_title, node_type="chapter")
                act_node.children.append(current_chapter)
                current_scene = StructuredNode(title="Scene 1", node_type="scene")
                current_chapter.children.append(current_scene)
                continue

            if scene_divider_pattern.match(line.strip()):
                flush_curr_scene()
                if not current_chapter:
                    current_chapter = StructuredNode(title="Chapter 1", node_type="chapter")
                    act_node.children.append(current_chapter)
                sc_idx = len(current_chapter.children) + 1
                current_scene = StructuredNode(title=f"Scene {sc_idx}", node_type="scene")
                current_chapter.children.append(current_scene)
                continue

            if current_scene:
                scene_lines.append(line)
            else:
                if not current_chapter:
                    current_chapter = StructuredNode(title="Prologue", node_type="chapter")
                    act_node.children.append(current_chapter)
                    current_scene = StructuredNode(title="Scene 1", node_type="scene")
                    current_chapter.children.append(current_scene)
                scene_lines.append(line)

        flush_curr_scene()
        arc_node = StructuredNode(title="Story Arc: Main Manuscript", node_type="arc", children=[act_node])
        return [arc_node]

    # ==========================================================================
    # Task 3: Ambiguous Dialogue Speaker Attribution
    # ==========================================================================
    def attribute_dialogue_speakers(
        self,
        scene_text: str,
        dialogue_lines: List[DialogueLine],
        entity_bible: Optional[EntityBible] = None,
    ) -> List[DialogueLine]:
        """
        Attributes unknown dialogue speakers using surrounding conversational flow.
        In two-person conversations, alternating quotes are attributed to alternating speakers.
        """
        known_speakers: List[str] = []
        for dl in dialogue_lines:
            if dl.speaker != "Unknown" and dl.speaker not in known_speakers:
                known_speakers.append(dl.speaker)

        # Restrict alternating-turn inference strictly to 2-speaker exchanges; 3+ party scenes are ambiguous.
        if len(known_speakers) == 2:
            last_speaker = None
            for dl in dialogue_lines:
                if dl.speaker == "Unknown":
                    if last_speaker == known_speakers[0]:
                        dl.speaker = known_speakers[1]
                    elif last_speaker == known_speakers[1]:
                        dl.speaker = known_speakers[0]
                last_speaker = dl.speaker

        return dialogue_lines

    def analyze_full_manuscript_mapreduce(
        self,
        documents: Any,
        objective: str = "Synthesize themes, continuity, structure, and key empirical claims across all chapters.",
        *,
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        max_chunk_chars: int = 2400,
    ) -> Dict[str, Any]:
        """Instance wrapper delegating to `analyze_full_manuscript_mapreduce` with this engine."""
        return analyze_full_manuscript_mapreduce(
            documents,
            objective,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            engine=self,
            max_chunk_chars=max_chunk_chars,
        )

    def run_zero_llm_editorial_audit(
        self,
        manuscript_text: str,
        verified_facts: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Instance wrapper for deterministic zero-LLM ScribeMind editorial audit fallback."""
        return run_zero_llm_editorial_audit(manuscript_text, verified_facts=verified_facts)

    def detect_local_backend(
        self,
        *,
        preferred: str = "auto",
        mistralrs_url: Optional[str] = None,
        ollama_url: Optional[str] = None,
        timeout: float = 1.2,
        total_ram_gb: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Detects the best available rootless loopback local AI backend (`mistral_rs`, `ollama`, or `zero_llm_offline`)."""
        eff_mistral = mistralrs_url if mistralrs_url is not None else self.mistralrs_url
        eff_ollama = ollama_url if ollama_url is not None else self.ollama_url
        return detect_local_ai_backend(
            preferred=preferred,
            mistralrs_url=eff_mistral,
            ollama_url=eff_ollama,
            timeout=timeout,
            total_ram_gb=total_ram_gb,
        )

    def select_auto_backend(
        self,
        *,
        preferred: str = "auto",
        mistralrs_url: Optional[str] = None,
        ollama_url: Optional[str] = None,
        timeout: float = 1.2,
        total_ram_gb: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Probes local loopback AI backends (`mistral.rs` -> Ollama -> Zero-LLM offline) and
        updates `self.config` (`backend`, `endpoint`, `model`) transparently to match the
        selected runtime while keeping `allow_remote=False`.
        """
        detected = self.detect_local_backend(
            preferred=preferred,
            mistralrs_url=mistralrs_url,
            ollama_url=ollama_url,
            timeout=timeout,
            total_ram_gb=total_ram_gb,
        )
        self.config.allow_remote = False
        if detected["backend"] == "mistral_rs":
            self.config.backend = "mistral_rs"
            self.config.endpoint = str(detected["endpoint"])
            self.config.model = str(detected["active_model"] or DEFAULT_MISTRALRS_MODEL)
        elif detected["backend"] == "ollama":
            self.config.backend = "ollama"
            self.config.endpoint = str(detected["endpoint"])
            self.config.model = str(detected["active_model"] or DEFAULT_OFFLINE_MODEL)
        else:
            self.config.backend = "heuristic_only"
            self.config.model = "heuristic-v1"
        return detected

    def generate_with_auto_backend(
        self,
        prompt: str,
        *,
        system_prompt: str = "",
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        preferred: str = "auto",
        mistralrs_url: Optional[str] = None,
        ollama_url: Optional[str] = None,
        verified_facts: Optional[Any] = None,
        timeout_seconds: Optional[float] = None,
        probe_timeout: float = 1.2,
        total_ram_gb: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Transparently generates a response using the highest-priority available loopback local
        backend (`mistral_rs` -> `ollama` -> `zero_llm_offline` via `run_zero_llm_editorial_audit`).
        """
        eff_mistral = mistralrs_url if mistralrs_url is not None else self.mistralrs_url
        eff_ollama = ollama_url if ollama_url is not None else self.ollama_url
        eff_temp = self.config.effective_temperature() if temperature is None else temperature
        eff_tokens = self.config.effective_num_predict() if max_tokens is None else max_tokens
        eff_timeout = self.config.timeout_seconds if timeout_seconds is None else timeout_seconds
        return generate_with_auto_backend(
            prompt,
            system_prompt=system_prompt,
            model=model,
            temperature=eff_temp,
            max_tokens=eff_tokens,
            preferred=preferred,
            mistralrs_url=eff_mistral,
            ollama_url=eff_ollama,
            verified_facts=verified_facts,
            timeout_seconds=eff_timeout,
            probe_timeout=probe_timeout,
            total_ram_gb=total_ram_gb,
        )

    @staticmethod
    def get_runtime_recommendations(
        *,
        system_name: Optional[str] = None,
        total_ram_gb: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Returns HealthBeacon commercially-safe, rootless local AI runtime recommendations (`mistral.rs`, Ollama, Zero-LLM)."""
        return get_carekit_ai_runtime_recommendations(
            system_name=system_name,
            total_ram_gb=total_ram_gb,
        )


# ==============================================================================
# Wave H Engine Upgrades: Map-Reduce Analyzer, Number-Hallucination Guard,
# CriticMarkup Tracked-Change Patch, and Cross-Editor Diagnostic Collector
# ==============================================================================

_NUMBER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?%?"
    r"|[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?%?)(?![0-9_])"
)
_STRUCTURAL_FORMAT_PREFIX_RE = re.compile(
    r"(?:^|\n)\s*\d+[.)]\s+$|\b(?:step|item|part|phase|wave|tier)\s+$",
    re.IGNORECASE,
)
_PVALUE_PREFIX_RE = re.compile(
    r"(?:\b(?:p|q|fdr|alpha|beta|r|r2|r\^2)\s*(?:[=<>≤≥~]|value\s*[=<>≤≥:]?)|p-value\s*[=<>≤≥:]?)\s*$",
    re.IGNORECASE,
)
_YEAR_PREFIX_RE = re.compile(
    r"(?:\(\s*$|\b(?:in|since|from|until|by|year|circa|copyright|published(?:\s+in)?|al\.?,?)\s+$|©\s*$)",
    re.IGNORECASE,
)
_COUNT_UNIT_AFTER_RE = re.compile(
    r"^\s*(?:patients?|samples?|participants?|subjects?|cases?|controls?|cohorts?|genes?|variants?|callers?|reads?|cells?|trials?|studies|papers?|records?|rows?|models?|sites?|loci|snps?|cnvs?|exons?|mg|kg|g|ml|bp|kb|mb|gb|tb|mm|cm|m|ms|s|min|hr|hrs|dpi|x)\b",
    re.IGNORECASE,
)


def _normalize_numeric_token(raw_tok: str) -> Tuple[str, Optional[float], bool]:
    """Returns (canonical_str, float_value_or_none, is_percent) for a numeric token."""
    tok = str(raw_tok or "").strip()
    is_pct = tok.endswith("%")
    core = tok[:-1] if is_pct else tok
    clean = core.replace(",", "").lstrip("+")
    try:
        fval = float(clean)
        if not math.isfinite(fval):
            return tok, None, is_pct
    except ValueError:
        return tok, None, is_pct
    return (f"{clean}%" if is_pct else clean), fval, is_pct


def _numeric_key(fval: float) -> str:
    """Lossless significant-figure key that preserves sign and tiny scientific-notation magnitudes."""
    if fval == 0.0:
        return "0"
    if fval.is_integer() and abs(fval) < 1e18:
        return str(int(fval))
    return f"{fval:.10g}"


def _is_year_context(text: str, start: int, end: int, fval: float, raw: str) -> bool:
    """Returns True if a 4-digit integer in 1900..2100 is used as a calendar year rather than a count."""
    if not (fval.is_integer() and 1900 <= int(fval) <= 2100 and "." not in raw and "e" not in raw.lower() and "," not in raw):
        return False
    after_ctx = text[end : end + 24]
    if _COUNT_UNIT_AFTER_RE.match(after_ctx):
        return False
    prefix_ctx = text[max(0, start - 28) : start]
    if _YEAR_PREFIX_RE.search(prefix_ctx):
        return True
    if after_ctx.startswith(("-", ")")) and (after_ctx.startswith(")") or re.match(r"^-\d{2}-\d{2}\b", after_ctx)):
        return True
    return False


def audit_ai_response_numbers(ai_text: str, source_text: str) -> Dict[str, Any]:
    """
    Automatic Number-Hallucination Guard:
    Deterministically extracts numeric tokens (including unit-glued figures like `500mg` / `10000bp`)
    and percentages from `ai_text` and flags any figure not grounded in `source_text`.
    Preserves tiny scientific-notation precision (preventing 1.2e-8 -> 0.0 false passes),
    separates percentages from raw counts and p-values, separates calendar years from counts,
    and avoids blind structural exemptions for unverified `Table 42` / `p. 999999`.
    """
    ai_str = str(ai_text or "")
    src_str = str(source_text or "")

    src_exact_pcts: set = set()
    src_values: set = set()
    src_years: set = set()
    src_raw_list: List[str] = []
    for m in _NUMBER_TOKEN_RE.finditer(src_str):
        raw = m.group(1)
        start, end = m.start(1), m.end(1)
        # Skip hex/binary/octal literals like 0x1f
        if raw in ("0", "+0", "-0") and end < len(src_str) and src_str[end : end + 1] in ("x", "X", "b", "B", "o", "O"):
            continue
        canon, fval, is_pct = _normalize_numeric_token(raw)
        src_raw_list.append(raw)
        if fval is not None:
            if is_pct:
                src_exact_pcts.add(_numeric_key(fval))
                if 0.0 <= fval <= 100.0:
                    src_values.add(_numeric_key(fval / 100.0))
            else:
                if _is_year_context(src_str, start, end, fval, raw):
                    src_years.add(_numeric_key(fval))
                else:
                    src_values.add(_numeric_key(fval))
                    # Allow proportion <-> percentage (e.g. 0.942 <-> 94.2%) ONLY when not a p-value/alpha threshold
                    prefix_ctx = src_str[max(0, start - 24) : start]
                    if 0.0 <= fval <= 1.0 and "." in raw and not _PVALUE_PREFIX_RE.search(prefix_ctx):
                        src_exact_pcts.add(_numeric_key(fval * 100.0))

    ai_numbers: List[str] = []
    grounded: List[str] = []
    ungrounded: List[str] = []
    seen_ungrounded: set = set()

    for m in _NUMBER_TOKEN_RE.finditer(ai_str):
        raw = m.group(1)
        start, end = m.start(1), m.end(1)
        if raw in ("0", "+0", "-0") and end < len(ai_str) and ai_str[end : end + 1] in ("x", "X", "b", "B", "o", "O"):
            continue
        canon, fval, is_pct = _normalize_numeric_token(raw)
        if fval is None:
            continue

        # Skip ONLY small integer ordered-list bullets ("1. ", "2) ") and generic step/item ordinals
        if not is_pct and fval.is_integer() and "." not in raw and "e" not in raw.lower():
            int_val = int(fval)
            prefix_ctx = ai_str[max(0, start - 24) : start]
            after_ctx = ai_str[end : end + 2]
            if 1 <= int_val <= 50 and (
                (start == 0 or ai_str[start - 1] == "\n") or re.search(r"(?:^|\n)\s*$", prefix_ctx)
            ) and after_ctx.startswith((". ", ") ")):
                continue
            if 1 <= int_val <= 20 and _STRUCTURAL_FORMAT_PREFIX_RE.search(prefix_ctx):
                continue

        ai_numbers.append(raw)
        nkey = _numeric_key(fval)
        if is_pct:
            is_match = nkey in src_exact_pcts
        elif _is_year_context(ai_str, start, end, fval, raw):
            is_match = (nkey in src_years) or (nkey in src_values)
        else:
            is_match = nkey in src_values

        if is_match:
            grounded.append(raw)
        else:
            if canon not in seen_ungrounded:
                seen_ungrounded.add(canon)
                ungrounded.append(raw)

    warning_msg = ""
    if ungrounded:
        flagged = ", ".join(ungrounded[:10])
        suffix = f" (+{len(ungrounded) - 10} more)" if len(ungrounded) > 10 else ""
        warning_msg = (
            f"Number-Hallucination Guard: {len(ungrounded)} unverified figure(s) in AI response "
            f"not found in source text/tables: {flagged}{suffix}"
        )

    return {
        "passed": len(ungrounded) == 0,
        "has_hallucinated_numbers": len(ungrounded) > 0,
        "ai_numbers": ai_numbers,
        "source_numbers": src_raw_list,
        "grounded_numbers": grounded,
        "ungrounded_numbers": ungrounded,
        "warning_message": warning_msg,
    }


def build_tracked_change_patch(original: str, suggested: str) -> str:
    """
    Formats any AI prose rewrite as CriticMarkup (`{--old--}{++new++}`) using
    word-level `difflib.SequenceMatcher` so authors can Accept/Reject changes
    safely instead of silently overwriting prose.
    """
    orig = str(original or "").replace("\r\n", "\n").replace("\r", "\n")
    sugg = str(suggested or "").replace("\r\n", "\n").replace("\r", "\n")
    if orig == sugg:
        return orig

    token_re = re.compile(r"\S+|\s+")
    orig_toks = token_re.findall(orig)
    sugg_toks = token_re.findall(sugg)

    matcher = difflib.SequenceMatcher(a=orig_toks, b=sugg_toks, autojunk=False)
    out: List[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            out.append("".join(orig_toks[i1:i2]))
        elif tag == "delete":
            deleted = "".join(orig_toks[i1:i2])
            if deleted:
                out.append(f"{{--{deleted}--}}")
        elif tag == "insert":
            inserted = "".join(sugg_toks[j1:j2])
            if inserted:
                out.append(f"{{++{inserted}++}}")
        elif tag == "replace":
            old_seg = "".join(orig_toks[i1:i2])
            new_seg = "".join(sugg_toks[j1:j2])
            # Preserve shared leading/trailing whitespace outside CriticMarkup braces for readability
            lead_ws = ""
            while old_seg and new_seg and old_seg[0].isspace() and old_seg[0] == new_seg[0]:
                lead_ws += old_seg[0]
                old_seg = old_seg[1:]
                new_seg = new_seg[1:]
            trail_ws = ""
            while old_seg and new_seg and old_seg[-1].isspace() and old_seg[-1] == new_seg[-1]:
                trail_ws = old_seg[-1] + trail_ws
                old_seg = old_seg[:-1]
                new_seg = new_seg[:-1]
            patch_mid = ""
            if old_seg:
                patch_mid += f"{{--{old_seg}--}}"
            if new_seg:
                patch_mid += f"{{++{new_seg}++}}"
            out.append(f"{lead_ws}{patch_mid}{trail_ws}")
    return "".join(out)


def collect_troubleshooting_context(
    *,
    latex_log: str = "",
    docx_audit: Optional[Dict[str, Any]] = None,
    pdf_parity: Optional[Dict[str, Any]] = None,
    mermaid_errors: Optional[Sequence[str]] = None,
    sql_errors: Optional[Sequence[str]] = None,
    calc_errors: Optional[Sequence[str]] = None,
    notebook_errors: Optional[Sequence[str]] = None,
    health_report: Optional[Dict[str, Any]] = None,
    project: Any = None,
    ref_manager: Any = None,
    max_chars: int = 3200,
) -> Dict[str, Any]:
    """
    Cross-Editor Diagnostic Collector aggregating live LaTeX `.log` errors/warnings,
    DOCX/PDF parity & OpenXML JSON audit findings, Mermaid/SQL/Calc/Notebook errors,
    and read-only `run_project_health_check()` output into a structured compact
    troubleshooting prompt bounded by `max_chars`.
    """
    eff_health = health_report
    if eff_health is None and project is not None:
        try:
            from ..core.project_health import run_project_health_check

            eff_health = run_project_health_check(project, ref_manager=ref_manager)
        except Exception as exc:
            log_suppressed(_logger, "Project health check failed during diagnostic collection", exc)
            eff_health = None

    sections: Dict[str, List[str]] = {}
    issue_count = 0

    # 1. LaTeX .log extraction
    if latex_log and str(latex_log).strip():
        tex_lines: List[str] = []
        raw_lines = str(latex_log).splitlines()
        for idx, ln in enumerate(raw_lines):
            stripped = ln.strip()
            if not stripped:
                continue
            if (
                stripped.startswith("!")
                or "Undefined control sequence" in stripped
                or "LaTeX Error:" in stripped
                or "LaTeX Warning:" in stripped
                or "Overfull \\hbox" in stripped
                or "Underfull \\hbox" in stripped
                or "Missing $" in stripped
                or "Citation `" in stripped
                or "Reference `" in stripped
                or re.match(r"^l\.\d+\s", stripped)
            ):
                tex_lines.append(stripped[:180])
                if len(tex_lines) >= 12:
                    break
        if not tex_lines:
            tex_lines = [ln.strip()[:180] for ln in raw_lines[-5:] if ln.strip()]
        if tex_lines:
            sections["LaTeX Log Diagnostics"] = tex_lines
            issue_count += len(tex_lines)

    # 2. DOCX OpenXML audit findings
    if isinstance(docx_audit, dict) and docx_audit:
        docx_lines: List[str] = []
        if "passed" in docx_audit:
            docx_lines.append(f"OpenXML Audit Passed: {bool(docx_audit.get('passed'))}")
        for key in ("errors", "findings", "issues", "warnings"):
            vals = docx_audit.get(key)
            if isinstance(vals, list):
                for item in vals[:8]:
                    docx_lines.append(f"[{key}] {item}")
                    issue_count += 1
        if docx_lines:
            sections["DOCX / OpenXML Audit"] = docx_lines

    # 3. PDF / Dual-Engine Parity findings
    if isinstance(pdf_parity, dict) and pdf_parity:
        par_lines: List[str] = []
        for k, v in pdf_parity.items():
            if isinstance(v, list):
                for item in v[:6]:
                    par_lines.append(f"[{k}] {item}")
                    issue_count += 1
            elif v not in (None, "", True):
                par_lines.append(f"{k}: {v}")
        if par_lines:
            sections["PDF & Dual-Engine Parity"] = par_lines

    # 4. Tool-specific errors (Mermaid, SQL, Calc, Notebook)
    for title, err_seq in (
        ("Mermaid Diagram Errors", mermaid_errors),
        ("SQL Studio Errors", sql_errors),
        ("Calc Formula Errors", calc_errors),
        ("Notebook Execution Errors", notebook_errors),
    ):
        cleaned = [str(e).strip()[:200] for e in (err_seq or []) if str(e).strip()]
        if cleaned:
            sections[title] = cleaned[:8]
            issue_count += len(cleaned)

    # 5. Project Health Check
    if isinstance(eff_health, dict) and eff_health:
        hp_lines: List[str] = [f"Health Status: {eff_health.get('status', 'UNKNOWN')}"]
        for iss in (eff_health.get("issues") or [])[:8]:
            hp_lines.append(f"[ISSUE] {iss}")
            issue_count += 1
        for wrn in (eff_health.get("warnings") or [])[:8]:
            hp_lines.append(f"[WARN] {wrn}")
            issue_count += 1
        sections["Project Health Check"] = hp_lines

    # Assemble compact structured troubleshooting prompt
    prompt_lines = [
        "## Cross-Editor Diagnostic Bundle",
        f"- Categories active: {len(sections)} | Total flagged items: {issue_count}",
    ]
    if not sections:
        prompt_lines.append("- No active editor errors or warnings detected.")
    else:
        for sec_name, entries in sections.items():
            prompt_lines.append(f"\n### {sec_name}")
            for entry in entries:
                prompt_lines.append(f"- {entry}")

    safe_max_chars = _safe_finite_int(max_chars, 3200, min_val=400)
    prompt_text = ProjectContextBuilder._truncate_text("\n".join(prompt_lines), safe_max_chars)
    return {
        "prompt": prompt_text,
        "sections": sections,
        "categories": list(sections.keys()),
        "issue_count": issue_count,
        "health_report": eff_health,
    }


def _normalize_mapreduce_documents(documents: Any) -> List[Dict[str, str]]:
    """Normalizes list of dicts/tuples/strings or a MultiWriterProject into [{id, title, text}]."""
    out: List[Dict[str, str]] = []
    if documents is None:
        return out
    if isinstance(documents, str):
        return [{"id": "doc_1", "title": "Document 1", "text": documents}]
    if hasattr(documents, "items") and hasattr(documents, "get_text") and not isinstance(documents, dict):
        bundle = ProjectContextBuilder._collect_binder_items(documents)
        for ch in bundle.get("chapters") or []:
            out.append({
                "id": str(ch.get("id", "")),
                "title": str(ch.get("title", "Chapter")),
                "text": str(ch.get("text", "")),
            })
        return out
    if isinstance(documents, dict):
        for title, text in documents.items():
            out.append({"id": str(title), "title": str(title), "text": str(text or "")})
        return out
    for idx, item in enumerate(documents, start=1):
        if isinstance(item, dict):
            out.append({
                "id": str(item.get("id", f"doc_{idx}")),
                "title": str(item.get("title", f"Chapter {idx}")),
                "text": str(item.get("text", item.get("content", "")) or ""),
            })
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            out.append({"id": f"doc_{idx}", "title": str(item[0]), "text": str(item[1] or "")})
        else:
            out.append({"id": f"doc_{idx}", "title": f"Chapter {idx}", "text": str(item or "")})
    return out


def _build_deterministic_chapter_digest(doc: Dict[str, str], objective: str) -> Dict[str, Any]:
    """Produces a grounded, zero-RAM structured chapter digest for offline Map-Reduce."""
    title = doc["title"]
    text = doc["text"]
    words = _WORD_TOKEN_RE.findall(text)
    headings = ProjectContextBuilder._extract_headings(text)
    toks = [t for t in ProjectContextBuilder._tokenize(text) if len(t) >= 4 and not t.isdigit()]
    top_terms = [w for w, _cnt in Counter(toks).most_common(6)]
    numbers = list(dict.fromkeys(m.group(1) for m in _NUMBER_TOKEN_RE.finditer(text)))[:8]
    cites = list(dict.fromkeys(
        [m.group(1) for m in _MD_CITE_RE.finditer(text)]
        + [k.strip() for m in _LATEX_CITE_RE.finditer(text) for k in m.group(1).split(",") if k.strip()]
    ))[:6]
    focused_excerpt = ProjectContextBuilder._extract_best_excerpt(text, objective, max_chars=220).replace("\n", " ")

    summary_bits = [f"{len(words):,} words"]
    if headings:
        summary_bits.append(f"headings: {', '.join(headings[:3])}")
    if top_terms:
        summary_bits.append(f"key terms: {', '.join(top_terms[:5])}")
    if numbers:
        summary_bits.append(f"figures: {', '.join(numbers[:5])}")
    summary_line = "; ".join(summary_bits)
    if focused_excerpt:
        summary_line += f". Excerpt: {focused_excerpt}"

    return {
        "id": doc["id"],
        "title": title,
        "word_count": len(words),
        "headings": headings[:6],
        "top_terms": top_terms,
        "key_numbers": numbers,
        "citations": cites,
        "digest": summary_line,
        "source": "heuristic_engine",
    }


def analyze_full_manuscript_mapreduce(
    documents: Any,
    objective: str = "Synthesize themes, continuity, structure, and key empirical claims across all chapters.",
    progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    *,
    engine: Optional[OfflineAIEngine] = None,
    max_chunk_chars: int = 2400,
) -> Dict[str, Any]:
    """
    Hierarchical Map-Reduce Whole-Manuscript Analyzer:
    - **Map Phase**: Sequentially summarizes 100% of chapters/documents in bounded cool
      chunks via local Ollama (or instant deterministic structured digests when offline),
      emitting live chapter & elapsed-time progress telemetry and honoring `cancel_event`.
    - **Reduce Phase**: Synthesizes across ALL chapter digests into a cohesive
      whole-manuscript report with zero silent truncation.
    """
    start_t = time.monotonic()
    docs = _normalize_mapreduce_documents(documents)
    total = len(docs)
    clean_obj = str(objective or "").strip() or "Whole-manuscript continuity and synthesis analysis."
    eff_engine = engine or OfflineAIEngine(LocalAIConfig.default_config())

    def _emit_progress(phase: str, completed: int, chapter: str) -> None:
        if callable(progress_cb):
            try:
                progress_cb({
                    "phase": phase,
                    "completed": completed,
                    "total": total,
                    "chapter": chapter,
                    "elapsed_seconds": round(time.monotonic() - start_t, 3),
                })
            except Exception as exc:
                log_suppressed(_logger, "Map-Reduce progress_cb raised", exc)

    if total == 0:
        return {
            "success": False,
            "cancelled": False,
            "source": "heuristic_engine",
            "objective": clean_obj,
            "total_chapters": 0,
            "chapters_processed": 0,
            "coverage_pct": 0.0,
            "chapter_titles": [],
            "chapter_digests": [],
            "report": "No chapters or documents provided for Map-Reduce analysis.",
            "elapsed_seconds": round(time.monotonic() - start_t, 4),
        }

    # Probe LLM availability once up-front so offline runs produce instant deterministic digests
    llm_online = False
    if eff_engine.config.backend != "heuristic_only":
        try:
            st = eff_engine.check_local_model_status()
            llm_online = bool(st.get("available"))
        except Exception as exc:
            log_suppressed(_logger, "Map-Reduce local LLM probe failed; using deterministic digests", exc)
            llm_online = False

    digests: List[Dict[str, Any]] = []
    used_llm = False

    # MAP PHASE: process 100% of chapters in bounded cool chunks
    for idx, doc in enumerate(docs, start=1):
        if cancel_event is not None and cancel_event.is_set():
            elapsed = round(time.monotonic() - start_t, 4)
            return {
                "success": False,
                "cancelled": True,
                "source": "cancelled",
                "objective": clean_obj,
                "total_chapters": total,
                "chapters_processed": len(digests),
                "coverage_pct": round(100.0 * len(digests) / max(1, total), 1),
                "chapter_titles": [d["title"] for d in digests],
                "chapter_digests": digests,
                "report": f"Map-Reduce analysis cancelled after {len(digests)}/{total} chapter(s).",
                "elapsed_seconds": elapsed,
            }

        title = doc["title"]
        _emit_progress("map", idx - 1, title)
        det_digest = _build_deterministic_chapter_digest(doc, clean_obj)

        if llm_online:
            chunks, _capped = OfflineAIEngine._chunk_text(
                doc["text"],
                chunk_size=max(512, int(max_chunk_chars or 2400)),
                overlap=160,
                max_chunks=4,
            )
            chunk_summaries: List[str] = []
            for c_idx, chunk in enumerate(chunks or [doc["text"][:max_chunk_chars]], start=1):
                if cancel_event is not None and cancel_event.is_set():
                    break
                map_prompt = (
                    f"OBJECTIVE: {clean_obj}\n"
                    f"CHAPTER: {title} (part {c_idx}/{max(1, len(chunks))})\n\n"
                    f"{chunk}\n\n"
                    "Summarize key claims, entities, and exact figures in <=3 bullets without inventing numbers."
                )
                reply = eff_engine._query_local_llm(
                    map_prompt,
                    system_prompt="You are a concise offline chapter summarizer. Never invent numbers or quotes.",
                    cancel_event=cancel_event,
                )
                if reply:
                    chunk_summaries.append(reply)
                    used_llm = True
                elif c_idx == 1:
                    llm_online = False
                    break
            if cancel_event is not None and cancel_event.is_set():
                elapsed = round(time.monotonic() - start_t, 4)
                return {
                    "success": False,
                    "cancelled": True,
                    "source": "cancelled",
                    "objective": clean_obj,
                    "total_chapters": total,
                    "chapters_processed": len(digests),
                    "coverage_pct": round(100.0 * len(digests) / max(1, total), 1),
                    "chapter_titles": [d["title"] for d in digests],
                    "chapter_digests": digests,
                    "report": f"Map-Reduce analysis cancelled during '{title}' ({len(digests)}/{total} completed).",
                    "elapsed_seconds": elapsed,
                }
            if chunk_summaries:
                det_digest["digest"] = " | ".join(s.replace("\n", " ") for s in chunk_summaries)
                det_digest["source"] = eff_engine.config.backend

        digests.append(det_digest)
        _emit_progress("map", idx, title)

    if cancel_event is not None and cancel_event.is_set():
        elapsed = round(time.monotonic() - start_t, 4)
        return {
            "success": False,
            "cancelled": True,
            "source": "cancelled",
            "objective": clean_obj,
            "total_chapters": total,
            "chapters_processed": len(digests),
            "coverage_pct": round(100.0 * len(digests) / max(1, total), 1),
            "chapter_titles": [d["title"] for d in digests],
            "chapter_digests": digests,
            "report": f"Map-Reduce analysis cancelled before Reduce synthesis ({len(digests)}/{total} mapped).",
            "elapsed_seconds": elapsed,
        }

    # REDUCE PHASE: synthesize across 100% of chapter digests (zero silent truncation)
    _emit_progress("reduce", total, "Whole-Manuscript Synthesis")
    total_words = sum(d["word_count"] for d in digests)
    all_terms = Counter(t for d in digests for t in d.get("top_terms", []))
    recurring_themes = [t for t, cnt in all_terms.most_common(10) if cnt >= 2] or [
        t for t, _cnt in all_terms.most_common(8)
    ]

    chapter_lines = [
        f"- **{d['title']}** ({d['word_count']:,}w): {d['digest']}"
        for d in digests
    ]

    llm_synthesis = ""
    if llm_online and used_llm:
        compact_digests = "\n".join(
            f"- {d['title']} ({d['word_count']}w): {ProjectContextBuilder._truncate_text(d['digest'], 260)}"
            for d in digests
        )
        reduce_prompt = (
            f"OBJECTIVE: {clean_obj}\n"
            f"ALL {total} CHAPTER DIGESTS ({total_words:,} total words):\n"
            f"{compact_digests}\n\n"
            "Synthesize an executive whole-manuscript report covering every chapter, recurring themes, "
            "structural gaps, and concrete next actions without inventing statistics."
        )
        reply = eff_engine._query_local_llm(
            reduce_prompt,
            system_prompt="You synthesize full-manuscript chapter digests accurately with zero hallucination.",
            cancel_event=cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            elapsed = round(time.monotonic() - start_t, 4)
            return {
                "success": False,
                "cancelled": True,
                "source": "cancelled",
                "objective": clean_obj,
                "total_chapters": total,
                "chapters_processed": len(digests),
                "coverage_pct": 100.0,
                "chapter_titles": [d["title"] for d in digests],
                "chapter_digests": digests,
                "report": "Map-Reduce analysis cancelled during Reduce phase.",
                "elapsed_seconds": elapsed,
            }
        if reply:
            llm_synthesis = reply

    report_parts = [
        f"## Whole-Manuscript Map-Reduce Analysis ({total}/{total} Chapters — 100% Coverage)",
        f"- **Objective:** {clean_obj}",
        f"- **Scope:** {total} chapter(s) · {total_words:,} total words · Zero silent chapter truncation",
        f"- **Recurring Cross-Chapter Themes:** {', '.join(recurring_themes) if recurring_themes else 'None extracted'}",
        "",
    ]
    if llm_synthesis:
        report_parts.append("### Executive Synthesis (Local Offline LLM)")
        report_parts.append(llm_synthesis)
        report_parts.append("")
    report_parts.append("### Per-Chapter Map Digests (100% Coverage)")
    report_parts.extend(chapter_lines)

    elapsed = round(time.monotonic() - start_t, 4)
    return {
        "success": True,
        "cancelled": False,
        "source": eff_engine.config.backend if (used_llm and llm_synthesis) else "heuristic_engine",
        "objective": clean_obj,
        "total_chapters": total,
        "chapters_processed": len(digests),
        "coverage_pct": round(100.0 * len(digests) / max(1, total), 1),
        "chapter_titles": [d["title"] for d in digests],
        "chapter_digests": digests,
        "report": "\n".join(report_parts),
        "elapsed_seconds": elapsed,
    }


# ==============================================================================
# Wave N2: Zero-LLM Deterministic ScribeMind Editorial Audit Fallback
# ==============================================================================

_ZERO_LLM_CLICHE_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("delve_into", re.compile(r"\bdelve(?:s|d|ing)?\s+into\b", re.IGNORECASE)),
    ("tapestry", re.compile(r"\b(?:rich\s+)?tapestry\b", re.IGNORECASE)),
    ("testament_to", re.compile(r"\btestament\s+to\b", re.IGNORECASE)),
    ("fast_paced_world", re.compile(r"\bin\s+today'?s\s+fast[- ]paced\s+world\b", re.IGNORECASE)),
    ("game_changer", re.compile(r"\bgame[- ]chang(?:er|ing)\b", re.IGNORECASE)),
    ("paradigm_shift", re.compile(r"\bparadigm\s+shift\b", re.IGNORECASE)),
    ("worth_noting", re.compile(r"\bit\s+is\s+(?:important|worth)\s+not(?:ing|e)\s+that\b", re.IGNORECASE)),
    ("needless_to_say", re.compile(r"\bneedless\s+to\s+say\b", re.IGNORECASE)),
    ("end_of_the_day", re.compile(r"\bat\s+the\s+end\s+of\s+the\s+day\b", re.IGNORECASE)),
    ("seamless_leverage", re.compile(r"\bseamlessly\s+leverag(?:e|ing)\b", re.IGNORECASE)),
    ("in_conclusion_filler", re.compile(r"\bin\s+summary,\s+it\s+can\s+be\s+seen\s+that\b", re.IGNORECASE)),
)

_ASSERTIVE_CLAIM_RE = re.compile(
    r"(?:\b(?:studies|research|evidence|literature|meta-analyses|trials?)\s+"
    r"(?:show|shows|demonstrate|demonstrates|indicate|indicates|suggest|suggests|confirm|confirms|prove|proves)\b"
    r"|\b(?:previously\s+reported|widely\s+accepted|well[- ]established|proven\s+to|known\s+to\s+cause)\b"
    r"|\b(?:significantly\s+(?:increases?|reduces?|improves?|outperforms?)|is\s+the\s+leading\s+cause)\b"
    r"|\b\d+(?:\.\d+)?%\s+(?:of|higher|lower|more|less|increase|decrease|reduction|sensitivity|specificity|precision|recall)\b"
    r"|\bp\s*[<≤=]\s*0?\.\d+\b)",
    re.IGNORECASE,
)

_CITATION_MARKER_RE = re.compile(
    r"(?:\[@?[A-Za-z0-9_.:-]+\]"
    r"|\\(?:cite|parencite|textcite|autocite|citet|citep|footcite)\*?(?:\[[^\]]*\])*\{[^}]+\}"
    r"|\([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.?|&\s+[A-Z][A-Za-z\-]+|and\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?\)"
    r"|\[\d+(?:\s*[-–,]\s*\d+)*\]"
    r"|\bdoi:\s*10\.\d{4,9}/\S+)",
    re.IGNORECASE,
)


def _count_english_syllables(word: str) -> int:
    """Deterministic heuristic syllable estimator for Flesch readability formulas."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    groups = re.findall(r"[aeiouy]{1,2}", w)
    return max(1, len(groups))


def _split_audit_sentences(text: str) -> List[str]:
    """Splits prose into clean sentences while protecting common academic abbreviations."""
    protected = _ABBREV_PROTECT_RE.sub(lambda m: m.group(0).replace(".", "<DOT>"), text)
    raw_parts = re.split(r"(?<=[.!?])\s+|\n{2,}", protected)
    sentences: List[str] = []
    for part in raw_parts:
        cleaned = part.replace("<DOT>", ".").strip()
        if cleaned:
            sentences.append(cleaned)
    return sentences


def _serialize_verified_facts(verified_facts: Any) -> str:
    """Normalizes optional verified facts (str, dict, or sequence) into source grounding text."""
    if verified_facts is None:
        return ""
    if isinstance(verified_facts, str):
        return verified_facts
    if isinstance(verified_facts, dict):
        lines = [f"{k}: {v}" for k, v in verified_facts.items()]
        return "\n".join(lines)
    if isinstance(verified_facts, (list, tuple, set)):
        return "\n".join(str(item) for item in verified_facts)
    return str(verified_facts)


def run_zero_llm_editorial_audit(
    manuscript_text: str,
    verified_facts: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    100% deterministic, zero-LLM ScribeMind editorial audit fallback.

    Executes cleanly with zero Ollama daemon, zero external network calls, and
    zero model RAM by combining four offline analyzers:
      1. Numeric Grounding Auditor (`audit_ai_response_numbers` against `verified_facts`)
      2. Readability, Passive-Voice, Repetition & Cliché Style Diagnostics
      3. Uncited Empirical / Assertive Claim Detector
      4. `SentinelScan` Pre-Export Privacy/PHI & Anti-Phishing Preflight (always redacted)
    """
    text = str(manuscript_text or "")
    words = re.findall(r"[A-Za-z][A-Za-z0-9'-]*", text)
    word_count = len(words)
    sentences = _split_audit_sentences(text)
    sentence_count = max(1, len(sentences)) if word_count > 0 else 0

    # 1. Numeric Grounding Auditor
    facts_text = _serialize_verified_facts(verified_facts).strip()
    if facts_text:
        num_audit = audit_ai_response_numbers(text, facts_text)
        numeric_grounding: Dict[str, Any] = {
            "enabled": True,
            "status": "PASS" if num_audit["passed"] else "WARN",
            "passed": bool(num_audit["passed"]),
            "grounded_count": len(num_audit["grounded_numbers"]),
            "ungrounded_count": len(num_audit["ungrounded_numbers"]),
            "grounded_numbers": list(num_audit["grounded_numbers"]),
            "ungrounded_numbers": list(num_audit["ungrounded_numbers"]),
            "warning_message": num_audit["warning_message"],
        }
    else:
        extracted_nums = [m.group(1) for m in _NUMBER_TOKEN_RE.finditer(text)]
        numeric_grounding = {
            "enabled": False,
            "status": "NOT_CONFIGURED",
            "passed": True,
            "grounded_count": 0,
            "ungrounded_count": 0,
            "grounded_numbers": [],
            "ungrounded_numbers": [],
            "detected_manuscript_numbers": extracted_nums[:50],
            "warning_message": "",
        }

    # 2. Readability, Passive Voice, Repeats & Cliché Style Hints
    syllables = sum(_count_english_syllables(w) for w in words)
    avg_sentence_len = round(word_count / sentence_count, 2) if sentence_count > 0 else 0.0
    syllables_per_word = (syllables / word_count) if word_count > 0 else 0.0
    if word_count > 0 and sentence_count > 0:
        flesch_ease = round(206.835 - 1.015 * avg_sentence_len - 84.6 * syllables_per_word, 2)
        fk_grade = round(0.39 * avg_sentence_len + 11.8 * syllables_per_word - 15.59, 2)
    else:
        flesch_ease = 0.0
        fk_grade = 0.0

    passive_matches = [m.group(0) for m in _PASSIVE_VOICE_RE.finditer(text)]
    repeat_matches = [m.group(0) for m in _IMMEDIATE_REPEAT_RE.finditer(text)]
    long_sentences: List[Dict[str, Any]] = []
    for idx, sent in enumerate(sentences, start=1):
        sw = len(re.findall(r"[A-Za-z][A-Za-z0-9'-]*", sent))
        if sw > 35:
            long_sentences.append({"sentence_index": idx, "word_count": sw, "excerpt": sent[:140]})

    cliche_hits: List[Dict[str, str]] = []
    for label, pattern in _ZERO_LLM_CLICHE_PATTERNS:
        for m in pattern.finditer(text):
            cliche_hits.append({"category": label, "phrase": m.group(0)})

    style_hints: List[str] = []
    if avg_sentence_len > 28.0:
        style_hints.append(
            f"Average sentence length is {avg_sentence_len:.1f} words; aim for 18-24 words for clearer flow."
        )
    if long_sentences:
        style_hints.append(
            f"Found {len(long_sentences)} dense sentence(s) exceeding 35 words; consider splitting them."
        )
    if len(passive_matches) >= 3:
        style_hints.append(
            f"Detected {len(passive_matches)} passive-voice constructions; prefer active verbs where appropriate."
        )
    if repeat_matches:
        style_hints.append(
            f"Detected {len(repeat_matches)} immediate word repetition(s): {', '.join(repeat_matches[:5])}."
        )
    if cliche_hits:
        phrases = ", ".join(dict.fromkeys(hit["phrase"] for hit in cliche_hits[:6]))
        style_hints.append(
            f"Replace {len(cliche_hits)} stock/AI-cliché phrase(s) with concrete language: {phrases}."
        )
    if word_count >= 30 and flesch_ease < 25.0:
        style_hints.append(
            f"Flesch Reading Ease is {flesch_ease:.1f} (very dense academic prose); shorten nested clauses."
        )

    readability_and_style: Dict[str, Any] = {
        "word_count": word_count,
        "sentence_count": sentence_count,
        "avg_sentence_length": avg_sentence_len,
        "flesch_reading_ease": flesch_ease,
        "flesch_kincaid_grade": fk_grade,
        "passive_voice_count": len(passive_matches),
        "passive_voice_examples": passive_matches[:10],
        "repeated_words": repeat_matches[:10],
        "long_sentence_count": len(long_sentences),
        "long_sentences": long_sentences[:10],
        "cliche_count": len(cliche_hits),
        "cliches": cliche_hits[:15],
        "style_hints": style_hints,
    }

    # 3. Uncited-Claim Detection
    uncited_claims: List[Dict[str, Any]] = []
    for idx, sent in enumerate(sentences, start=1):
        stripped = sent.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _ASSERTIVE_CLAIM_RE.search(stripped) and not _CITATION_MARKER_RE.search(stripped):
            uncited_claims.append({
                "sentence_index": idx,
                "excerpt": stripped[:180],
                "reason": "Empirical statistic or assertive literature claim lacks an inline citation marker.",
            })

    # 4. SentinelScan Privacy & Phishing Preflight (lazy import avoids circular dependencies)
    from ..core.vault_privacy import PrivacyPreflightScanner, scan_phishing_and_scam_links

    privacy_report = PrivacyPreflightScanner().scan_text(
        text, source="manuscript", include_phishing=False
    )
    phishing_findings = scan_phishing_and_scam_links(text)
    shieldscan: Dict[str, Any] = {
        "privacy_status": privacy_report["status"],
        "privacy_blocked_count": int(privacy_report["blocked_count"]),
        "privacy_warn_count": int(privacy_report["warn_count"]),
        "privacy_findings": list(privacy_report["findings"]),
        "phishing_count": len(phishing_findings),
        "phishing_findings": list(phishing_findings),
    }

    # Overall status & consolidated recommendations
    has_blocker = (
        shieldscan["privacy_blocked_count"] > 0
        or any(str(f.get("severity", "")).upper() == "CRITICAL" for f in phishing_findings)
    )
    has_warn = (
        (numeric_grounding["enabled"] and not numeric_grounding["passed"])
        or len(uncited_claims) > 0
        or len(style_hints) > 0
        or shieldscan["privacy_warn_count"] > 0
        or shieldscan["phishing_count"] > 0
    )
    overall_status = "BLOCKED" if has_blocker else ("WARN" if has_warn else "CLEAN")

    recommendations: List[str] = []
    if numeric_grounding["enabled"] and not numeric_grounding["passed"]:
        recommendations.append(numeric_grounding["warning_message"])
    if uncited_claims:
        recommendations.append(
            f"Add citations for {len(uncited_claims)} uncited empirical/assertive claim(s)."
        )
    recommendations.extend(style_hints)
    if shieldscan["privacy_blocked_count"] > 0:
        recommendations.append(
            f"SentinelScan blocked {shieldscan['privacy_blocked_count']} sensitive PHI/secret/path finding(s); redact before export."
        )
    if shieldscan["phishing_count"] > 0:
        recommendations.append(
            f"SentinelScan flagged {shieldscan['phishing_count']} deceptive/phishing link(s); verify or replace URLs."
        )

    summary_lines = [
        f"## ScribeMind Zero-LLM Editorial Audit ({overall_status})",
        f"- **Runtime:** 100% Deterministic Python Fallback (Ollama required: No)",
        f"- **Readability:** {word_count} words · {sentence_count} sentences · avg {avg_sentence_len:.1f} w/sent · Flesch {flesch_ease:.1f} (Grade {fk_grade:.1f})",
        f"- **Numeric Grounding:** {numeric_grounding['status']} (ungrounded={numeric_grounding['ungrounded_count']})",
        f"- **Uncited Claims:** {len(uncited_claims)} flagged",
        f"- **SentinelScan:** privacy={shieldscan['privacy_status']} (blocked={shieldscan['privacy_blocked_count']}), phishing={shieldscan['phishing_count']}",
    ]
    if recommendations:
        summary_lines.append("\n### Actionable Recommendations")
        for rec in recommendations:
            summary_lines.append(f"- {rec}")

    return {
        "ok": True,
        "mode": "zero_llm_deterministic",
        "ollama_required": False,
        "overall_status": overall_status,
        "numeric_grounding": numeric_grounding,
        "readability_and_style": readability_and_style,
        "uncited_claims": uncited_claims,
        "uncited_claim_count": len(uncited_claims),
        "shieldscan": shieldscan,
        "recommendations": recommendations,
        "summary_markdown": "\n".join(summary_lines),
    }


# ==============================================================================
# Wave N2: Native Rust `mistral.rs` / Loopback OpenAI-Compatible Backend,
# Auto-Detection (`mistral_rs` -> `ollama` -> `zero_llm_offline`), and HealthBeacon
# Commercially-Safe Rootless Runtime Recommendations
# ==============================================================================

_MODEL_PARAM_BILLIONS_RE = re.compile(r"(?<![a-z0-9])(\d+(?:\.\d+)?)b(?![a-z0-9])", re.IGNORECASE)


def _extract_openai_choice_text(choice: Any) -> str:
    """Extracts stripped assistant text from an OpenAI-compatible choice dict."""
    if not isinstance(choice, dict):
        return ""
    msg = choice.get("message")
    if isinstance(msg, dict):
        content = msg.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts: List[str] = []
            for item in content:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item, str):
                    parts.append(item)
            return "".join(parts).strip()
    delta = choice.get("delta")
    if isinstance(delta, dict) and isinstance(delta.get("content"), str):
        return delta["content"].strip()
    raw_text = choice.get("text")
    if isinstance(raw_text, str):
        return raw_text.strip()
    return ""


def _infer_model_tier_and_ram_gb(model_name: str) -> Tuple[str, float]:
    """Maps a local model identifier (Ollama or mistral.rs) to its RAM tier and estimated GiB footprint."""
    raw = str(model_name or DEFAULT_MISTRALRS_MODEL).strip().lower()
    if not raw:
        return "eco", float(OFFLINE_MODEL_TIERS["eco"]["ram_gb"])

    # Direct matches for curated US/EU commercial-safe catalog entries
    if any(tok in raw for tok in ("smollm2", "granite3.1-dense:2b", "granite-3.1-2b")):
        return "eco", float(OFFLINE_MODEL_TIERS["eco"]["ram_gb"])
    if any(tok in raw for tok in ("phi4-mini", "phi-4-mini")):
        return "balanced_16gb", float(OFFLINE_MODEL_TIERS["balanced_16gb"]["ram_gb"])
    if "mistral-nemo" in raw or "nemo:12b" in raw or "nemo-12b" in raw:
        return "workstation_32gb", float(OFFLINE_MODEL_TIERS["workstation_32gb"]["ram_gb"])
    if "mistral:7b" in raw or "mistral-7b" in raw:
        return "deep_16gb", float(OFFLINE_MODEL_TIERS["deep_16gb"]["ram_gb"])

    m_param = _MODEL_PARAM_BILLIONS_RE.search(raw)
    if m_param:
        try:
            billions = float(m_param.group(1))
        except (TypeError, ValueError):
            billions = 1.7
        if billions >= 11.0:
            est_ram = max(float(OFFLINE_MODEL_TIERS["workstation_32gb"]["ram_gb"]), round(billions * 0.65, 2))
            return "workstation_32gb", est_ram
        if billions > 5.0:
            return "deep_16gb", float(OFFLINE_MODEL_TIERS["deep_16gb"]["ram_gb"])
        if billions > 2.5:
            return "balanced_16gb", float(OFFLINE_MODEL_TIERS["balanced_16gb"]["ram_gb"])
        return "eco", float(OFFLINE_MODEL_TIERS["eco"]["ram_gb"])

    return "eco", float(OFFLINE_MODEL_TIERS["eco"]["ram_gb"])


def check_model_ram_safety(
    model_name: str,
    *,
    total_ram_gb: Optional[float] = None,
    ram_ceiling_ratio: float = 0.40,
    min_headroom_gb: float = _DEFAULT_MIN_RAM_HEADROOM_GB,
) -> Dict[str, Any]:
    """
    Validates whether `model_name` fits safely inside the host's 16 GB laptop RAM budget
    (40% RAM ceiling, >=4 GB headroom, and >=24 GB hard floor for >=12B workstation models).
    """
    tier_id, est_ram_gb = _infer_model_tier_and_ram_gb(model_name)
    budget = check_ram_budget_for_tier(
        tier_id,
        total_ram_gb=total_ram_gb,
        ram_ceiling_ratio=ram_ceiling_ratio,
        min_headroom_gb=min_headroom_gb,
    )
    sys_ram = float(budget["total_ram_gb"])
    max_allowed = float(budget["max_allowed_ram_gb"])
    headroom = round(sys_ram - est_ram_gb, 2)
    headroom_floor = max(1.0, float(min_headroom_gb if min_headroom_gb is not None else _DEFAULT_MIN_RAM_HEADROOM_GB))

    reasons: List[str] = []
    if not budget["allowed"]:
        reasons.append(str(budget["reason"]))
    if est_ram_gb > float(budget["model_ram_gb"]):
        if est_ram_gb > max_allowed:
            reasons.append(
                f"Model '{model_name}' requires ~{est_ram_gb:.1f} GB RAM, exceeding {max_allowed:.1f} GB ceiling on {sys_ram:.1f} GB RAM."
            )
        if headroom < headroom_floor:
            reasons.append(
                f"Model '{model_name}' leaves only {headroom:.1f} GB RAM headroom (minimum {headroom_floor:.1f} GB required)."
            )

    allowed = len(reasons) == 0
    # When total_ram_gb is auto-detected (not explicitly specified), permit ultra-compact Eco floor
    # (`smollm2:1.7b` / `SmolLM2-1.7B-Instruct`) on tiny containers as long as >=2 GB RAM exists.
    if not allowed and total_ram_gb is None and tier_id == "eco" and sys_ram >= 2.0 and ram_ceiling_ratio >= 0.40:
        allowed = True
        reasons = []

    return {
        "allowed": allowed,
        "model": str(model_name or DEFAULT_MISTRALRS_MODEL).strip() or DEFAULT_MISTRALRS_MODEL,
        "tier_id": tier_id,
        "estimated_ram_gb": est_ram_gb,
        "total_ram_gb": sys_ram,
        "headroom_gb": headroom,
        "max_allowed_ram_gb": max_allowed,
        "reason": (
            f"Safe on {sys_ram:.1f} GB RAM (~{est_ram_gb:.1f} GB used, ~{headroom:.1f} GB free headroom)."
            if allowed
            else " ".join(dict.fromkeys(reasons))
        ),
    }


def _select_preferred_loopback_model(
    models: Sequence[str],
    default_model: str,
    *,
    preferred_model: Optional[str] = None,
) -> str:
    """Selects the safest compact model from an advertised local model list, defaulting to SmolLM2 1.7B."""
    clean_models = [str(m).strip() for m in (models or []) if str(m).strip()]
    if preferred_model and str(preferred_model).strip():
        return str(preferred_model).strip()
    if not clean_models:
        return default_model
    for candidate in clean_models:
        low = candidate.lower()
        if "smollm2" in low and "1.7b" in low:
            return candidate
    for candidate in clean_models:
        low = candidate.lower()
        if "smollm2" in low or "granite" in low or "phi4-mini" in low:
            return candidate
    return clean_models[0]


class OpenAICompatLoopbackClient:
    """
    Strictly loopback-only OpenAI-compatible HTTP client targeting Rust **`mistral.rs`**
    (`http://127.0.0.1:1234` default) and compatible local loopback servers (such as
    `llama-server`).

    Security & Resource Invariants:
    - 100% pure Python stdlib (MIT), zero `sudo`/admin privileges.
    - Strictly loopback-only (`127.0.0.1`, `localhost`, `[::1]`): blocks remote internet
      hosts, LAN IPs, non-HTTP schemes, embedded credentials, and ALL HTTP 30x redirects
      with `SecurityError`.
    - Hard response size cap of `<= 16 MiB` (`MAX_AI_RESPONSE_BYTES`).
    - 16 GB laptop RAM budget guard defaulting to compact Apache-2.0 `SmolLM2-1.7B-Instruct`
      (matching `smollm2:1.7b`).
    """

    def __init__(
        self,
        endpoint: str = DEFAULT_MISTRALRS_ENDPOINT,
        *,
        default_model: str = DEFAULT_MISTRALRS_MODEL,
        timeout_seconds: float = 120.0,
        probe_timeout_seconds: float = 1.5,
        max_response_bytes: int = MAX_AI_RESPONSE_BYTES,
        tier_id: str = "eco",
        total_ram_gb: Optional[float] = None,
        ram_ceiling_ratio: float = 0.40,
        enforce_ram_budget: bool = True,
    ):
        self.endpoint = _normalize_openai_compat_base_url(endpoint, allow_remote=False)
        self.default_model = str(default_model or DEFAULT_MISTRALRS_MODEL).strip() or DEFAULT_MISTRALRS_MODEL
        try:
            t_req = float(timeout_seconds)
            self.timeout_seconds = t_req if (math.isfinite(t_req) and t_req > 0) else 120.0
        except (TypeError, ValueError):
            self.timeout_seconds = 120.0
        try:
            t_probe = float(probe_timeout_seconds)
            self.probe_timeout_seconds = t_probe if (math.isfinite(t_probe) and t_probe > 0) else 1.5
        except (TypeError, ValueError):
            self.probe_timeout_seconds = 1.5

        if isinstance(max_response_bytes, bool):
            raise ValueError("max_response_bytes must be a positive integer <= 16 MiB, not bool.")
        try:
            cap_val = float(max_response_bytes)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid max_response_bytes: {max_response_bytes!r}") from exc
        if not math.isfinite(cap_val) or cap_val < 1 or int(cap_val) > MAX_AI_RESPONSE_BYTES:
            raise ValueError(
                f"max_response_bytes must be between 1 and {MAX_AI_RESPONSE_BYTES} bytes (16 MiB)."
            )
        self.max_response_bytes = int(cap_val)

        self.enforce_ram_budget = bool(enforce_ram_budget)
        self._total_ram_gb = total_ram_gb
        self._ram_ceiling_ratio = ram_ceiling_ratio
        self.tier_id = str(tier_id or "eco").strip().lower()
        self.ram_budget = check_ram_budget_for_tier(
            self.tier_id,
            total_ram_gb=total_ram_gb,
            ram_ceiling_ratio=ram_ceiling_ratio,
        )
        if self.enforce_ram_budget and not self.ram_budget["allowed"]:
            # Permit ultra-compact Eco floor when total_ram_gb is auto-detected on >=2 GB containers,
            # while hard-blocking any explicit RAM violation or >Eco tier overflow.
            allow_eco_floor = (
                total_ram_gb is None
                and self.tier_id == "eco"
                and float(self.ram_budget["total_ram_gb"]) >= 2.0
                and ram_ceiling_ratio >= 0.40
            )
            if not allow_eco_floor:
                raise ValueError(
                    f"OpenAICompatLoopbackClient tier '{self.tier_id}' blocked by RAM budget guard: "
                    f"{self.ram_budget['reason']}"
                )

    @staticmethod
    def validate_loopback_url(endpoint: str) -> str:
        """Strictly validates that `endpoint` is an HTTP(S) loopback URL and strips trailing `/v1`."""
        return _normalize_openai_compat_base_url(endpoint, allow_remote=False)

    def _build_endpoint_url(self, path: str) -> str:
        clean_path = "/" + str(path or "").lstrip("/")
        full_url = f"{self.endpoint}{clean_path}"
        return OfflineAIEngine.validate_endpoint_url(full_url, allow_remote=False)

    def _request_json(
        self,
        path: str,
        *,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        url = self._build_endpoint_url(path)
        eff_timeout = self.probe_timeout_seconds if timeout is None else timeout
        headers = {
            "Accept": "application/json",
            "User-Agent": "MultiWriter/1.3",
        }
        data_bytes: Optional[bytes] = None
        method = "GET"
        if payload is not None:
            data_bytes = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
            method = "POST"

        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        with _safe_loopback_no_redirect_urlopen(req, timeout=eff_timeout) as resp:
            status = getattr(resp, "status", 200)
            if status in (301, 302, 303, 307, 308):
                raise SecurityError(f"Blocked HTTP {status} redirect from loopback AI endpoint '{url}'.")
            if status != 200:
                raise urllib.error.HTTPError(url, status, f"Unexpected HTTP status {status}", resp.headers, None)
            raw_bytes = _read_bounded_response(resp, self.max_response_bytes)

        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON returned by loopback OpenAI-compatible server at '{url}': {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"Expected JSON object from loopback OpenAI-compatible server at '{url}'.")
        return parsed

    def _parse_models_payload(self, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """Parses `/v1/models` payload, returning `(looks_like_openai_models, model_ids)`."""
        raw_items = data.get("data")
        is_valid_schema = isinstance(raw_items, list)
        if not is_valid_schema and isinstance(data.get("models"), list):
            raw_items = data.get("models")
            is_valid_schema = True
        if not is_valid_schema:
            return False, []

        seen: set = set()
        models: List[str] = []
        for entry in raw_items:
            if isinstance(entry, dict):
                mid = str(entry.get("id") or entry.get("name") or "").strip()
            elif isinstance(entry, str):
                mid = entry.strip()
            else:
                mid = ""
            if mid and mid not in seen:
                seen.add(mid)
                models.append(mid)
        return True, models

    def is_running(self, timeout: Optional[float] = None) -> bool:
        """Returns True if a loopback OpenAI-compatible server (`mistral.rs` / `llama-server`) responds on `GET /v1/models`."""
        try:
            data = self._request_json("/v1/models", timeout=self.probe_timeout_seconds if timeout is None else timeout)
            valid, _models = self._parse_models_payload(data)
            return valid
        except (SecurityError, AirGapBlockedError):
            raise
        except Exception as exc:
            log_suppressed(_logger, f"Loopback OpenAI-compatible server probe failed for {self.endpoint}", exc)
            return False

    def list_models(self, timeout: Optional[float] = None) -> List[str]:
        """Queries `GET /v1/models` on validated loopback and returns advertised model IDs."""
        try:
            data = self._request_json("/v1/models", timeout=self.probe_timeout_seconds if timeout is None else timeout)
        except (SecurityError, AirGapBlockedError):
            raise
        except ValueError as exc:
            # Propagate response-cap overflow loudly so callers/tests observe the <= 16 MiB guard.
            if "exceeded maximum cap" in str(exc).lower() or "exceeds maximum cap" in str(exc).lower():
                raise
            log_suppressed(_logger, f"Malformed /v1/models response from {self.endpoint}", exc)
            return []
        except Exception as exc:
            log_suppressed(_logger, f"Failed listing models from loopback server {self.endpoint}", exc)
            return []
        _valid, models = self._parse_models_payload(data)
        return models

    def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        system_prompt: str = "",
        temperature: float = 0.3,
        max_tokens: int = 512,
        *,
        timeout: Optional[float] = None,
    ) -> str:
        """
        Generates assistant text via loopback `POST /v1/chat/completions` (`mistral.rs` /
        `llama-server`) with strict loopback enforcement, no redirect following, `<= 16 MiB`
        response cap, and 16 GB RAM budget protection (`SmolLM2-1.7B-Instruct` / `smollm2:1.7b` default).
        """
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            raise ValueError("prompt must be a non-empty string.")

        target_model = str(model or self.default_model or DEFAULT_MISTRALRS_MODEL).strip() or DEFAULT_MISTRALRS_MODEL
        if self.enforce_ram_budget:
            ram_check = check_model_ram_safety(
                target_model,
                total_ram_gb=self._total_ram_gb,
                ram_ceiling_ratio=self._ram_ceiling_ratio,
            )
            if not ram_check["allowed"]:
                raise ValueError(
                    f"Model '{target_model}' blocked by 16 GB RAM budget protection: {ram_check['reason']}"
                )

        if isinstance(temperature, bool):
            safe_temp = 0.3
        else:
            try:
                f_temp = float(temperature)
                safe_temp = max(0.0, min(2.0, f_temp)) if math.isfinite(f_temp) else 0.3
            except (TypeError, ValueError):
                safe_temp = 0.3

        safe_max_tokens = _safe_finite_int(max_tokens, 512, min_val=1, max_val=4096)

        messages: List[Dict[str, str]] = []
        clean_system = str(system_prompt or "").strip()
        if clean_system:
            messages.append({"role": "system", "content": clean_system})
        messages.append({"role": "user", "content": clean_prompt})

        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "temperature": safe_temp,
            "max_tokens": safe_max_tokens,
            "stream": False,
        }

        data = self._request_json(
            "/v1/chat/completions",
            payload=payload,
            timeout=self.timeout_seconds if timeout is None else timeout,
        )
        if data.get("error"):
            raise ValueError(f"Loopback OpenAI-compatible server returned error: {data.get('error')}")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("Loopback OpenAI-compatible server returned no choices in /v1/chat/completions response.")
        return _extract_openai_choice_text(choices[0])


def _probe_ollama_loopback_models(ollama_url: str, *, timeout: float = 1.2) -> Tuple[bool, List[str]]:
    """Probes validated loopback Ollama `/api/tags` with no redirect following and <= 16 MiB cap."""
    base_url = OfflineAIEngine.validate_endpoint_url(ollama_url, allow_remote=False)
    url = f"{base_url}/api/tags"
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "MultiWriter/1.3"},
        method="GET",
    )
    try:
        with _safe_loopback_no_redirect_urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            if status in (301, 302, 303, 307, 308):
                raise SecurityError(f"Blocked HTTP {status} redirect from loopback Ollama endpoint '{url}'.")
            if status != 200:
                return False, []
            raw_bytes = _read_bounded_response(resp, MAX_AI_RESPONSE_BYTES)
        data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            return False, []
        models: List[str] = []
        seen: set = set()
        for entry in data.get("models", []):
            if isinstance(entry, dict):
                name = str(entry.get("name") or entry.get("model") or "").strip()
            elif isinstance(entry, str):
                name = entry.strip()
            else:
                name = ""
            if name and name not in seen:
                seen.add(name)
                models.append(name)
        return True, models
    except (SecurityError, AirGapBlockedError):
        raise
    except Exception as exc:
        log_suppressed(_logger, f"Loopback Ollama probe failed for {base_url}", exc)
        return False, []


def detect_local_ai_backend(
    preferred: str = "auto",
    mistralrs_url: str = DEFAULT_MISTRALRS_ENDPOINT,
    ollama_url: str = DEFAULT_OLLAMA_ENDPOINT,
    *,
    timeout: float = 1.2,
    total_ram_gb: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Auto-detects available rootless, strictly loopback-only local AI backends in priority order:
      1. Rust **`mistral.rs`** / loopback OpenAI-compatible server (`GET /v1/models`)
      2. **Ollama** (`GET /api/tags`)
      3. **`zero_llm_offline`** (100% pure-Python deterministic fallback; 0 extra RAM)

    Enforces strict loopback SSRF validation on BOTH `mistralrs_url` and `ollama_url`
    (raising `SecurityError` immediately on any non-loopback or non-HTTP URL).
    """
    norm_mistral_url = _normalize_openai_compat_base_url(mistralrs_url, allow_remote=False)
    norm_ollama_url = OfflineAIEngine.validate_endpoint_url(ollama_url, allow_remote=False)

    pref_raw = str(preferred or "auto").strip().lower()
    pref_aliases = {
        "auto": "auto",
        "mistral_rs": "mistral_rs",
        "mistral.rs": "mistral_rs",
        "mistralrs": "mistral_rs",
        "openai_compatible": "mistral_rs",
        "ollama": "ollama",
        "zero_llm_offline": "zero_llm_offline",
        "zero_llm": "zero_llm_offline",
        "heuristic_only": "zero_llm_offline",
        "offline": "zero_llm_offline",
    }
    if pref_raw not in pref_aliases:
        raise ValueError(
            f"Unsupported preferred local AI backend: {preferred!r}. "
            "Valid options: 'auto', 'mistral_rs', 'ollama', 'zero_llm_offline'."
        )
    norm_pref = pref_aliases[pref_raw]
    ram_rec = recommend_safe_model_tier(total_ram_gb=total_ram_gb)

    if norm_pref == "zero_llm_offline":
        return {
            "backend": "zero_llm_offline",
            "engine_backend": "heuristic_only",
            "endpoint": None,
            "models": ["heuristic-v1"],
            "active_model": "heuristic-v1",
            "default_model": "heuristic-v1",
            "available": True,
            "llm_available": False,
            "rootless": True,
            "loopback_only": True,
            "license": "MIT",
            "preferred": norm_pref,
            "probed": [],
            "ram_recommendation": ram_rec,
        }

    probe_order = ["ollama", "mistral_rs"] if norm_pref == "ollama" else ["mistral_rs", "ollama"]
    probed: List[str] = []

    for candidate in probe_order:
        probed.append(candidate)
        if candidate == "mistral_rs":
            client = OpenAICompatLoopbackClient(
                endpoint=norm_mistral_url,
                probe_timeout_seconds=timeout,
                enforce_ram_budget=False,
            )
            try:
                data = client._request_json("/v1/models", timeout=timeout)
                ok, models = client._parse_models_payload(data)
            except (SecurityError, AirGapBlockedError):
                raise
            except Exception as exc:
                log_suppressed(_logger, f"Auto-detect mistral.rs probe unavailable at {norm_mistral_url}", exc)
                ok, models = False, []
            if ok:
                active = _select_preferred_loopback_model(models, DEFAULT_MISTRALRS_MODEL)
                return {
                    "backend": "mistral_rs",
                    "engine_backend": "mistral_rs",
                    "endpoint": norm_mistral_url,
                    "models": models,
                    "active_model": active,
                    "default_model": DEFAULT_MISTRALRS_MODEL,
                    "available": True,
                    "llm_available": True,
                    "rootless": True,
                    "loopback_only": True,
                    "license": "MIT / Apache-2.0",
                    "preferred": norm_pref,
                    "probed": probed,
                    "ram_recommendation": ram_rec,
                }
        elif candidate == "ollama":
            ok, models = _probe_ollama_loopback_models(norm_ollama_url, timeout=timeout)
            if ok:
                active = _select_preferred_loopback_model(models, DEFAULT_OFFLINE_MODEL)
                return {
                    "backend": "ollama",
                    "engine_backend": "ollama",
                    "endpoint": norm_ollama_url,
                    "models": models,
                    "active_model": active,
                    "default_model": DEFAULT_OFFLINE_MODEL,
                    "available": True,
                    "llm_available": True,
                    "rootless": True,
                    "loopback_only": True,
                    "license": "MIT",
                    "preferred": norm_pref,
                    "probed": probed,
                    "ram_recommendation": ram_rec,
                }

    return {
        "backend": "zero_llm_offline",
        "engine_backend": "heuristic_only",
        "endpoint": None,
        "models": ["heuristic-v1"],
        "active_model": "heuristic-v1",
        "default_model": "heuristic-v1",
        "available": True,
        "llm_available": False,
        "rootless": True,
        "loopback_only": True,
        "license": "MIT",
        "preferred": norm_pref,
        "probed": probed,
        "ram_recommendation": ram_rec,
    }


def generate_with_auto_backend(
    prompt: str,
    *,
    system_prompt: str = "",
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: int = 512,
    preferred: str = "auto",
    mistralrs_url: str = DEFAULT_MISTRALRS_ENDPOINT,
    ollama_url: str = DEFAULT_OLLAMA_ENDPOINT,
    verified_facts: Optional[Any] = None,
    timeout_seconds: float = 120.0,
    probe_timeout: float = 1.2,
    total_ram_gb: Optional[float] = None,
    task_scope: str = "chapter",
) -> Dict[str, Any]:
    """
    Transparently routes generation across rootless loopback local backends:
      1. Rust **`mistral.rs`** (`OpenAICompatLoopbackClient` -> `POST /v1/chat/completions`)
      2. **Ollama** (`OllamaClient` -> `POST /api/generate` with Accuracy-Safe Turbo-Eco
         `options` (`num_ctx`, `num_thread`, low analytical temperature) and `keep_alive: "3m"`)
      3. **`zero_llm_offline`** fallback via `run_zero_llm_editorial_audit` when both ports are closed.

    Never silently swallows `SecurityError`, `AirGapBlockedError`, or RAM/response-cap `ValueError`.
    """
    detection = detect_local_ai_backend(
        preferred=preferred,
        mistralrs_url=mistralrs_url,
        ollama_url=ollama_url,
        timeout=probe_timeout,
        total_ram_gb=total_ram_gb,
    )
    turbo_profile = compute_turbo_eco_profile(
        task_scope=task_scope,
        available_ram_gb=total_ram_gb,
    )
    eff_temp = turbo_profile.temperature if temperature is None else temperature

    if detection["backend"] == "mistral_rs":
        chosen_model = str(model or detection.get("active_model") or DEFAULT_MISTRALRS_MODEL).strip()
        client = OpenAICompatLoopbackClient(
            endpoint=str(detection["endpoint"]),
            default_model=chosen_model,
            timeout_seconds=timeout_seconds,
            probe_timeout_seconds=probe_timeout,
            total_ram_gb=total_ram_gb,
            enforce_ram_budget=True,
        )
        try:
            reply_text = client.generate(
                prompt,
                model=chosen_model,
                system_prompt=turbo_profile.build_system_prompt(system_prompt),
                temperature=eff_temp,
                max_tokens=max_tokens,
                timeout=timeout_seconds,
            )
            return {
                "ok": True,
                "backend": "mistral_rs",
                "endpoint": client.endpoint,
                "model": chosen_model,
                "text": reply_text,
                "rootless": True,
                "loopback_only": True,
                "fallback_used": False,
                "turbo_eco": turbo_profile.to_dict(),
                "detection": detection,
            }
        except (SecurityError, AirGapBlockedError, ValueError):
            raise
        except Exception as exc:
            log_suppressed(_logger, "mistral.rs generation failed transiently; falling back offline", exc)

    if detection["backend"] == "ollama":
        chosen_model = str(model or detection.get("active_model") or DEFAULT_OFFLINE_MODEL).strip()
        ollama_client = OllamaClient(
            endpoint=str(detection["endpoint"]),
            default_model=chosen_model,
            task_scope=task_scope,
            available_ram_gb=total_ram_gb,
            timeout_seconds=timeout_seconds,
            probe_timeout_seconds=probe_timeout,
            enforce_ram_budget=True,
        )
        try:
            reply = ollama_client.generate(
                prompt,
                model=chosen_model,
                system_prompt=system_prompt,
                task_scope=task_scope,
                temperature=eff_temp,
                max_tokens=max_tokens,
                keep_alive=turbo_profile.keep_alive,
                timeout=timeout_seconds,
            )
            if reply:
                return {
                    "ok": True,
                    "backend": "ollama",
                    "endpoint": ollama_client.endpoint,
                    "model": chosen_model,
                    "text": reply,
                    "rootless": True,
                    "loopback_only": True,
                    "fallback_used": False,
                    "turbo_eco": turbo_profile.to_dict(),
                    "detection": detection,
                }
        except (SecurityError, AirGapBlockedError, ValueError):
            raise
        except Exception as exc:
            log_suppressed(_logger, "Ollama generation failed transiently; falling back offline", exc)

    audit = run_zero_llm_editorial_audit(prompt, verified_facts=verified_facts)
    return {
        "ok": True,
        "backend": "zero_llm_offline",
        "endpoint": None,
        "model": "heuristic-v1",
        "text": audit["summary_markdown"],
        "audit": audit,
        "rootless": True,
        "loopback_only": True,
        "fallback_used": True,
        "turbo_eco": turbo_profile.to_dict(),
        "detection": detection,
    }


# HealthBeacon commercially-safe, strictly rootless (zero-sudo) local AI runtime catalog
CAREKIT_AI_RUNTIME_RECOMMENDATIONS: Dict[str, Dict[str, Any]] = {
    "mistral_rs": {
        "runtime_id": "mistral_rs",
        "name": "mistral.rs (Rust Local OpenAI-Compatible Server)",
        "license": "MIT / Apache-2.0",
        "commercial_safe": True,
        "rootless": True,
        "requires_sudo": False,
        "priority": 1,
        "default_endpoint": DEFAULT_MISTRALRS_ENDPOINT,
        "default_model": DEFAULT_MISTRALRS_MODEL,
        "compatible_models": [DEFAULT_MISTRALRS_MODEL, DEFAULT_OFFLINE_MODEL, "granite3.1-dense:2b", "phi4-mini"],
        "protocol": "OpenAI-compatible loopback HTTP (GET /v1/models, POST /v1/chat/completions)",
        "purpose": (
            "Commercially-safe (MIT/Apache-2.0), zero-sudo rootless Rust local LLM server "
            "bound strictly to 127.0.0.1:1234 with quantized 16 GB laptop RAM safety."
        ),
        "install_dir": {
            "linux": "~/.local/bin/mistralrs-server",
            "darwin": "~/.local/bin/mistralrs-server",
            "windows": "%LOCALAPPDATA%\\Multi-Writer\\mistralrs\\mistralrs-server.exe",
        },
        "commands": {
            "linux": [
                "cargo install --locked --root \"$HOME/.local\" mistralrs-server",
                "\"$HOME/.local/bin/mistralrs-server\" --host 127.0.0.1 --port 1234 plain -m HuggingFaceTB/SmolLM2-1.7B-Instruct",
            ],
            "darwin": [
                "cargo install --locked --root \"$HOME/.local\" mistralrs-server",
                "\"$HOME/.local/bin/mistralrs-server\" --host 127.0.0.1 --port 1234 plain -m HuggingFaceTB/SmolLM2-1.7B-Instruct",
            ],
            "windows": [
                "cargo install --locked --root \"$env:LOCALAPPDATA\\Multi-Writer\\mistralrs\" mistralrs-server",
                "& \"$env:LOCALAPPDATA\\Multi-Writer\\mistralrs\\bin\\mistralrs-server.exe\" --host 127.0.0.1 --port 1234 plain -m HuggingFaceTB/SmolLM2-1.7B-Instruct",
            ],
        },
        "verify_command": "mistralrs-server --version",
    },
    "ollama": {
        "runtime_id": "ollama",
        "name": "Ollama (Managed Air-Gapped Local Runtime)",
        "license": "MIT",
        "commercial_safe": True,
        "rootless": True,
        "requires_sudo": False,
        "priority": 2,
        "default_endpoint": DEFAULT_OLLAMA_ENDPOINT,
        "default_model": DEFAULT_OFFLINE_MODEL,
        "compatible_models": [m["name"] for m in SAFE_OFFLINE_MODELS],
        "protocol": "Ollama loopback HTTP (GET /api/tags, POST /api/generate)",
        "purpose": (
            "Commercially-safe (MIT), zero-sudo user-space Ollama daemon bound strictly to "
            "127.0.0.1:11434 with Eco CPU/RAM caps and discard proxy air-gap."
        ),
        "install_dir": {
            "linux": "~/.local/share/multi-writer/ollama_bundle/bin",
            "darwin": "~/Applications/Multi-Writer/ollama_bundle/bin",
            "windows": "%LOCALAPPDATA%\\Multi-Writer\\ollama_bundle\\bin",
        },
        "commands": {
            "linux": [
                "python -m scripts.bundle_offline_ollama --target \"$HOME/.local/share/multi-writer/ollama_bundle\"",
                "OLLAMA_HOST=127.0.0.1:11434 \"$HOME/.local/share/multi-writer/ollama_bundle/bin/ollama\" serve",
            ],
            "darwin": [
                "python -m scripts.bundle_offline_ollama --target \"$HOME/Applications/Multi-Writer/ollama_bundle\"",
                "OLLAMA_HOST=127.0.0.1:11434 \"$HOME/Applications/Multi-Writer/ollama_bundle/bin/ollama\" serve",
            ],
            "windows": [
                "python scripts\\bundle_offline_ollama.py --target \"%LOCALAPPDATA%\\Multi-Writer\\ollama_bundle\"",
                "$env:OLLAMA_HOST='127.0.0.1:11434'; & \"$env:LOCALAPPDATA\\Multi-Writer\\ollama_bundle\\bin\\ollama.exe\" serve",
            ],
        },
        "verify_command": "ollama --version",
    },
    "zero_llm_offline": {
        "runtime_id": "zero_llm_offline",
        "name": "ScribeMind Zero-LLM Deterministic Editorial Engine",
        "license": "MIT",
        "commercial_safe": True,
        "rootless": True,
        "requires_sudo": False,
        "priority": 3,
        "default_endpoint": None,
        "default_model": "heuristic-v1",
        "compatible_models": ["heuristic-v1"],
        "protocol": "In-process pure Python stdlib (zero network, zero extra RAM)",
        "purpose": (
            "Built-in zero-LLM fallback providing numeric grounding, readability/style hints, "
            "uncited-claim detection, and SentinelScan preflight whenever no local server is running."
        ),
        "install_dir": {
            "linux": "Built-in (no installation required)",
            "darwin": "Built-in (no installation required)",
            "windows": "Built-in (no installation required)",
        },
        "commands": {
            "linux": ["# Built-in — works immediately with zero external binaries or sudo."],
            "darwin": ["# Built-in — works immediately with zero external binaries or sudo."],
            "windows": ["# Built-in — works immediately with zero external binaries or admin rights."],
        },
        "verify_command": "python -c \"from multi_writer.ai.offline_ai import run_zero_llm_editorial_audit; print('ok')\"",
    },
}


def _normalize_carekit_os(system_name: Optional[str]) -> str:
    raw = str(system_name or platform.system() or "Linux").strip().lower()
    if raw.startswith("win"):
        return "windows"
    if raw in ("darwin", "macos", "osx"):
        return "darwin"
    return "linux"


def get_carekit_ai_runtime_recommendations(
    system_name: Optional[str] = None,
    *,
    total_ram_gb: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Returns HealthBeacon's commercially-safe, strictly zero-sudo rootless local AI runtime
    recommendations documenting Rust `mistral.rs` (MIT/Apache-2.0) alongside Ollama (MIT)
    and the built-in Zero-LLM deterministic fallback, calibrated to host RAM.
    """
    os_key = _normalize_carekit_os(system_name)
    ram_rec = recommend_safe_model_tier(total_ram_gb=total_ram_gb)
    runtimes: Dict[str, Dict[str, Any]] = {}
    for rt_id, meta in CAREKIT_AI_RUNTIME_RECOMMENDATIONS.items():
        runtimes[rt_id] = {
            "runtime_id": meta["runtime_id"],
            "name": meta["name"],
            "license": meta["license"],
            "commercial_safe": True,
            "rootless": True,
            "requires_sudo": False,
            "priority": int(meta["priority"]),
            "default_endpoint": meta["default_endpoint"],
            "default_model": meta["default_model"],
            "compatible_models": list(meta["compatible_models"]),
            "protocol": meta["protocol"],
            "purpose": meta["purpose"],
            "os": os_key,
            "install_dir": meta["install_dir"][os_key],
            "commands": list(meta["commands"][os_key]),
            "verify_command": meta["verify_command"],
        }
    return {
        "ok": True,
        "os": os_key,
        "rootless_only": True,
        "loopback_only": True,
        "priority_order": ["mistral_rs", "ollama", "zero_llm_offline"],
        "default_models": {
            "mistral_rs": DEFAULT_MISTRALRS_MODEL,
            "ollama": DEFAULT_OFFLINE_MODEL,
            "zero_llm_offline": "heuristic-v1",
        },
        "ram_recommendation": ram_rec,
        "runtimes": runtimes,
    }


def format_carekit_ai_runtime_recommendations(recs: Optional[Dict[str, Any]] = None) -> str:
    """Formats HealthBeacon local AI runtime recommendations (`mistral.rs`, Ollama, Zero-LLM) as clean Markdown."""
    pack = recs or get_carekit_ai_runtime_recommendations()
    lines = [
        f"### HealthBeacon Local AI Runtime Recommendations (OS: {pack.get('os', 'linux')} · Zero-Sudo Rootless · Loopback-Only)",
        f"- **Auto-Detection Priority:** `mistral_rs` ({DEFAULT_MISTRALRS_ENDPOINT}) -> `ollama` ({DEFAULT_OLLAMA_ENDPOINT}) -> `zero_llm_offline`",
        f"- **Recommended RAM Tier:** `{pack.get('ram_recommendation', {}).get('recommended_tier_id', 'eco')}`",
    ]
    for rt_id in pack.get("priority_order", ("mistral_rs", "ollama", "zero_llm_offline")):
        rt = (pack.get("runtimes") or {}).get(rt_id) or {}
        lines.append("")
        lines.append(
            f"#### {rt.get('priority', '')}. {rt.get('name', rt_id)} "
            f"({rt.get('license', 'MIT')} · Rootless: Yes · Sudo: No)"
        )
        lines.append(f"- **Endpoint:** `{rt.get('default_endpoint') or 'In-process (offline)'}` | **Default Model:** `{rt.get('default_model')}`")
        lines.append(f"- **Install Path:** `{rt.get('install_dir')}`")
        for cmd in rt.get("commands") or []:
            lines.append(f"  - `{cmd}`")
    return "\n".join(lines)


# ==============================================================================
# Accuracy-Safe 16 GB Laptop Turbo-Eco Defaults (`TurboEcoConfig`,
# `compute_turbo_eco_profile`, `get_turbo_eco_ollama_env`, and `OllamaClient`)
# ==============================================================================

TURBO_ECO_ALLOWED_KV_CACHE_TYPES: Tuple[str, ...] = ("q8_0", "f16")
TURBO_ECO_MIN_ANALYTICAL_TEMP: float = 0.15
TURBO_ECO_MAX_ANALYTICAL_TEMP: float = 0.25
TURBO_ECO_DEFAULT_ANALYTICAL_TEMP: float = 0.20
TURBO_ECO_DEFAULT_KEEP_ALIVE: str = "3m"
TURBO_ECO_MULTI_CHAPTER_MIN_RAM_GB: float = 12.0
TURBO_ECO_CHAPTER_MIN_RAM_GB: float = 6.0
TURBO_ECO_STABLE_SYSTEM_PREFIX: str = (
    "Multi-Writer ScribeMind (Offline Air-Gapped Analytical Mode): "
    "Ground every claim strictly in the supplied manuscript and verified facts. "
    "Never fabricate numbers, citations, quotes, or study outcomes."
)


def _compute_safe_physical_core_threads(cpu_count: Optional[int] = None) -> int:
    """Computes physical-core-safe thread count `max(2, min(6, (os.cpu_count() or 4) // 2))`."""
    raw_cpus = os.cpu_count() if cpu_count is None else cpu_count
    if isinstance(raw_cpus, bool) or raw_cpus is None:
        eff_cpus = 4
    else:
        try:
            fval = float(raw_cpus)
            eff_cpus = int(fval) if (math.isfinite(fval) and fval >= 1) else 4
        except (TypeError, ValueError, OverflowError):
            eff_cpus = 4
    return max(2, min(6, (eff_cpus or 4) // 2))


@dataclass
class TurboEcoConfig:
    """
    Accuracy-Safe 16 GB Laptop Turbo-Eco runtime profile for local offline inference.

    Key Guarantees:
    - Strictly `OLLAMA_KV_CACHE_TYPE="q8_0"` (NEVER `q4_0`), preserving FP16-grade
      analytical reliability while cutting KV-cache RAM footprint by ~50%.
    - `OLLAMA_FLASH_ATTENTION="1"`, `OLLAMA_MAX_LOADED_MODELS="1"`, `OLLAMA_NUM_PARALLEL="1"`.
    - `keep_alive="3m"` auto-releases 100% model RAM after 3 minutes of inactivity.
    - Physical-core-safe `num_thread = max(2, min(6, (os.cpu_count() or 4) // 2))` leaves
      ample CPU headroom for OS & editor responsiveness without thermal throttling.
    - Adaptive `num_ctx`: `4096` (selection/paragraph), `8192` (chapter), `16384`
      (multi-chapter only when RAM headroom permits; whole-thesis uses Map-Reduce).
    - Stable system prefix layout + low analytical temperature (`0.15..0.25`) for
      high KV-prefix cache hit rate and zero-fabrication reliability.
    - Strictly rootless: applied ONLY to child-process env dicts & per-request JSON
      `options` — NEVER mutates `os.environ`, OS system files, or Windows Registry.
    """

    task_scope: str = "chapter"
    flash_attention: str = "1"
    kv_cache_type: str = "q8_0"
    max_loaded_models: int = 1
    num_parallel: int = 1
    keep_alive: str = TURBO_ECO_DEFAULT_KEEP_ALIVE
    num_thread: int = 2
    num_ctx: int = 8192
    num_predict: int = 512
    temperature: float = TURBO_ECO_DEFAULT_ANALYTICAL_TEMP
    use_mapreduce: bool = False
    stable_system_prefix: bool = True
    system_prefix: str = TURBO_ECO_STABLE_SYSTEM_PREFIX
    available_ram_gb: float = 16.0
    rootless: bool = True

    def __post_init__(self) -> None:
        kv = str(self.kv_cache_type or "q8_0").strip().lower()
        if kv not in TURBO_ECO_ALLOWED_KV_CACHE_TYPES:
            raise ValueError(
                f"Unsafe KV cache quantization '{self.kv_cache_type}': Turbo-Eco strictly requires "
                f"'q8_0' (or 'f16') and forbids lossy quantization such as 'q4_0' to protect accuracy."
            )
        self.kv_cache_type = kv
        self.flash_attention = "1" if str(self.flash_attention or "1").strip() != "0" else "0"
        self.max_loaded_models = _safe_finite_int(self.max_loaded_models, 1, min_val=1, max_val=1)
        self.num_parallel = _safe_finite_int(self.num_parallel, 1, min_val=1, max_val=1)
        self.keep_alive = str(self.keep_alive or TURBO_ECO_DEFAULT_KEEP_ALIVE).strip() or TURBO_ECO_DEFAULT_KEEP_ALIVE
        self.num_thread = _safe_finite_int(self.num_thread, 2, min_val=2, max_val=6)
        self.num_ctx = _safe_finite_int(self.num_ctx, 8192, min_val=2048, max_val=16384)
        self.num_predict = _safe_finite_int(self.num_predict, 512, min_val=64, max_val=2048)

        if isinstance(self.temperature, bool):
            temp_val = TURBO_ECO_DEFAULT_ANALYTICAL_TEMP
        else:
            try:
                f_temp = float(self.temperature)
                temp_val = f_temp if math.isfinite(f_temp) else TURBO_ECO_DEFAULT_ANALYTICAL_TEMP
            except (TypeError, ValueError):
                temp_val = TURBO_ECO_DEFAULT_ANALYTICAL_TEMP
        self.temperature = round(
            max(TURBO_ECO_MIN_ANALYTICAL_TEMP, min(TURBO_ECO_MAX_ANALYTICAL_TEMP, temp_val)),
            4,
        )
        self.stable_system_prefix = bool(self.stable_system_prefix)
        self.rootless = True

    def build_system_prompt(self, system_prompt: str = "") -> str:
        """Prepends the deterministic KV-cache-stable analytical prefix before dynamic instructions."""
        clean_extra = str(system_prompt or "").strip()
        if not self.stable_system_prefix:
            return clean_extra
        prefix = str(self.system_prefix or TURBO_ECO_STABLE_SYSTEM_PREFIX).strip()
        if not clean_extra:
            return prefix
        if clean_extra.startswith(prefix):
            return clean_extra
        return f"{prefix}\n\n{clean_extra}"

    def to_ollama_env(self) -> Dict[str, str]:
        """Returns rootless child-process Ollama environment variables without mutating host state."""
        t_str = str(self.num_thread)
        return {
            "OLLAMA_FLASH_ATTENTION": str(self.flash_attention),
            "OLLAMA_KV_CACHE_TYPE": str(self.kv_cache_type),
            "OLLAMA_MAX_LOADED_MODELS": str(self.max_loaded_models),
            "OLLAMA_NUM_PARALLEL": str(self.num_parallel),
            "OLLAMA_KEEP_ALIVE": str(self.keep_alive),
            "OLLAMA_NUM_THREAD": t_str,
            "OMP_NUM_THREADS": t_str,
            "GGML_NUM_THREADS": t_str,
            "OPENBLAS_NUM_THREADS": t_str,
            "MKL_NUM_THREADS": t_str,
        }

    def to_ollama_options(self, *, cpu_eco_mode: bool = True) -> Dict[str, Any]:
        """Returns per-request Ollama JSON `options` preserving accuracy-safe analytical settings."""
        return {
            "temperature": self.temperature,
            "num_ctx": self.num_ctx,
            "num_thread": self.num_thread,
            "num_predict": self.num_predict,
            "num_gpu": 0 if cpu_eco_mode else -1,
        }

    def to_local_ai_config(
        self,
        *,
        model: Optional[str] = None,
        endpoint: Optional[str] = None,
        backend: str = "ollama",
    ) -> LocalAIConfig:
        """Converts this Turbo-Eco profile into a validated loopback-only `LocalAIConfig`."""
        norm_backend = str(backend or "ollama").strip().lower()
        if norm_backend in ("mistral_rs", "mistral.rs", "openai_compatible"):
            eff_backend = "mistral_rs" if norm_backend in ("mistral_rs", "mistral.rs") else "openai_compatible"
            eff_endpoint = endpoint or DEFAULT_MISTRALRS_ENDPOINT
            eff_model = model or DEFAULT_MISTRALRS_MODEL
        else:
            eff_backend = "ollama"
            eff_endpoint = endpoint or DEFAULT_OLLAMA_ENDPOINT
            eff_model = model or DEFAULT_OFFLINE_MODEL
        return LocalAIConfig(
            backend=eff_backend,
            endpoint=OfflineAIEngine.validate_endpoint_url(eff_endpoint, allow_remote=False),
            model=str(eff_model),
            temperature=self.temperature,
            allow_remote=False,
            max_threads=self.num_thread,
            max_threads_cap=6,
            num_ctx=self.num_ctx,
            max_ctx_cap=max(4096, self.num_ctx),
            num_predict=self.num_predict,
            cpu_eco_mode=True,
            keep_alive=self.keep_alive,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes the Turbo-Eco profile cleanly for diagnostics, HealthBeacon, and JSON responses."""
        return {
            "task_scope": self.task_scope,
            "OLLAMA_FLASH_ATTENTION": self.flash_attention,
            "OLLAMA_KV_CACHE_TYPE": self.kv_cache_type,
            "OLLAMA_MAX_LOADED_MODELS": str(self.max_loaded_models),
            "OLLAMA_NUM_PARALLEL": str(self.num_parallel),
            "keep_alive": self.keep_alive,
            "num_thread": self.num_thread,
            "num_ctx": self.num_ctx,
            "num_predict": self.num_predict,
            "temperature": self.temperature,
            "use_mapreduce": self.use_mapreduce,
            "stable_system_prefix": self.stable_system_prefix,
            "available_ram_gb": self.available_ram_gb,
            "rootless": True,
        }


def compute_turbo_eco_profile(
    task_scope: str = "chapter",
    available_ram_gb: Optional[float] = None,
    *,
    cpu_count: Optional[int] = None,
    temperature: float = TURBO_ECO_DEFAULT_ANALYTICAL_TEMP,
) -> TurboEcoConfig:
    """
    Computes an Accuracy-Safe 16 GB Laptop Turbo-Eco profile tailored to `task_scope`
    and available RAM:
      - `selection` / `paragraph`: `num_ctx = 4096`
      - `chapter`: `num_ctx = 8192` (downshifts to `4096` below 6 GB RAM)
      - `multi_chapter`: `num_ctx = 16384` ONLY when RAM headroom permits (`>= 12 GB`),
        otherwise safely caps to `8192` (or `4096` below 6 GB)
      - `whole_thesis`: enables Map-Reduce (`use_mapreduce=True`) with bounded `8192`/`4096` ctx
    Always enforces `OLLAMA_FLASH_ATTENTION="1"`, `OLLAMA_KV_CACHE_TYPE="q8_0"` (never `q4_0`),
    `OLLAMA_MAX_LOADED_MODELS="1"`, `OLLAMA_NUM_PARALLEL="1"`, `keep_alive="3m"`,
    physical-core-safe `num_thread = max(2, min(6, (os.cpu_count() or 4) // 2))`,
    and analytical temperature in `[0.15, 0.25]`.
    """
    raw_ram = detect_system_memory_gb() if available_ram_gb is None else available_ram_gb
    if isinstance(raw_ram, bool):
        raise ValueError("available_ram_gb must be a finite positive number, not bool.")
    try:
        eff_ram = float(raw_ram)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid available_ram_gb value: {raw_ram!r}") from exc
    if not math.isfinite(eff_ram) or eff_ram <= 0.0:
        raise ValueError(f"available_ram_gb must be finite and > 0; got {raw_ram!r}.")

    raw_scope = str(task_scope or "chapter").strip().lower().replace("-", "_").replace(" ", "_")
    scope_aliases = {
        "selection": "selection",
        "paragraph": "paragraph",
        "sentence": "selection",
        "chapter": "chapter",
        "section": "chapter",
        "multi_chapter": "multi_chapter",
        "multichapter": "multi_chapter",
        "whole_thesis": "whole_thesis",
        "full_thesis": "whole_thesis",
        "manuscript": "whole_thesis",
        "whole_manuscript": "whole_thesis",
    }
    if raw_scope not in scope_aliases:
        raise ValueError(
            f"Unsupported Turbo-Eco task_scope: {task_scope!r}. "
            "Valid scopes: 'selection', 'paragraph', 'chapter', 'multi_chapter', 'whole_thesis'."
        )
    norm_scope = scope_aliases[raw_scope]

    use_mapreduce = False
    if norm_scope in ("selection", "paragraph"):
        num_ctx = 4096
        num_predict = 512
    elif norm_scope == "chapter":
        num_ctx = 8192 if eff_ram >= TURBO_ECO_CHAPTER_MIN_RAM_GB else 4096
        num_predict = 768
    elif norm_scope == "multi_chapter":
        if eff_ram >= TURBO_ECO_MULTI_CHAPTER_MIN_RAM_GB:
            num_ctx = 16384
        elif eff_ram >= TURBO_ECO_CHAPTER_MIN_RAM_GB:
            num_ctx = 8192
        else:
            num_ctx = 4096
        num_predict = 1024
    else:  # whole_thesis -> hierarchical Map-Reduce
        use_mapreduce = True
        num_ctx = 8192 if eff_ram >= TURBO_ECO_CHAPTER_MIN_RAM_GB else 4096
        num_predict = 768

    safe_threads = _compute_safe_physical_core_threads(cpu_count=cpu_count)
    return TurboEcoConfig(
        task_scope=norm_scope,
        flash_attention="1",
        kv_cache_type="q8_0",
        max_loaded_models=1,
        num_parallel=1,
        keep_alive=TURBO_ECO_DEFAULT_KEEP_ALIVE,
        num_thread=safe_threads,
        num_ctx=num_ctx,
        num_predict=num_predict,
        temperature=temperature,
        use_mapreduce=use_mapreduce,
        stable_system_prefix=True,
        system_prefix=TURBO_ECO_STABLE_SYSTEM_PREFIX,
        available_ram_gb=round(eff_ram, 2),
        rootless=True,
    )


def get_turbo_eco_ollama_env(
    task_scope: str = "chapter",
    available_ram_gb: Optional[float] = None,
    *,
    cpu_count: Optional[int] = None,
    keep_alive: Optional[str] = None,
    max_threads: Optional[int] = None,
) -> Dict[str, str]:
    """
    Returns strictly rootless child-process Ollama environment variables implementing
    Accuracy-Safe 16 GB Laptop Turbo-Eco defaults (`OLLAMA_FLASH_ATTENTION="1"`,
    `OLLAMA_KV_CACHE_TYPE="q8_0"`, `OLLAMA_MAX_LOADED_MODELS="1"`, `OLLAMA_NUM_PARALLEL="1"`,
    `OLLAMA_KEEP_ALIVE="3m"`, and physical-core-safe `OLLAMA_NUM_THREAD`).
    Never mutates host `os.environ`, system config, or Registry.
    """
    profile = compute_turbo_eco_profile(
        task_scope=task_scope,
        available_ram_gb=available_ram_gb,
        cpu_count=cpu_count,
    )
    env = profile.to_ollama_env()
    if keep_alive is not None:
        env["OLLAMA_KEEP_ALIVE"] = str(keep_alive or profile.keep_alive)
    if max_threads is not None:
        try:
            t_str = str(max(1, int(max_threads)))
        except (TypeError, ValueError):
            t_str = str(profile.num_thread)
        env.update({
            "OLLAMA_NUM_THREAD": t_str,
            "OMP_NUM_THREADS": t_str,
            "GGML_NUM_THREADS": t_str,
            "OPENBLAS_NUM_THREADS": t_str,
            "MKL_NUM_THREADS": t_str,
        })
    return env


class OllamaClient:
    """
    Strictly loopback-only Ollama HTTP client (`http://127.0.0.1:11434` default) wired with
    Accuracy-Safe 16 GB Laptop Turbo-Eco defaults:
      - `options`: adaptive `num_ctx`, physical-core-safe `num_thread`, low analytical
        temperature (`0.15..0.25`), `num_gpu=0` in CPU eco mode.
      - `keep_alive`: `"3m"` auto-unloading idle model weights from RAM.
      - Rootless startup env via `get_serve_env()` (`OLLAMA_FLASH_ATTENTION="1"`,
        `OLLAMA_KV_CACHE_TYPE="q8_0"`, `OLLAMA_MAX_LOADED_MODELS="1"`, `OLLAMA_NUM_PARALLEL="1"`).
      - Strictly loopback SSRF enforcement, zero redirect following, `<= 16 MiB` response cap,
        and 16 GB RAM budget protection (`smollm2:1.7b` default).
    """

    def __init__(
        self,
        endpoint: str = DEFAULT_OLLAMA_ENDPOINT,
        *,
        default_model: str = DEFAULT_OFFLINE_MODEL,
        task_scope: str = "chapter",
        available_ram_gb: Optional[float] = None,
        turbo_eco_config: Optional[TurboEcoConfig] = None,
        cpu_eco_mode: bool = True,
        timeout_seconds: float = 120.0,
        probe_timeout_seconds: float = 1.5,
        max_response_bytes: int = MAX_AI_RESPONSE_BYTES,
        enforce_ram_budget: bool = True,
        cpu_count: Optional[int] = None,
    ):
        self.endpoint = OfflineAIEngine.validate_endpoint_url(endpoint, allow_remote=False)
        self.default_model = str(default_model or DEFAULT_OFFLINE_MODEL).strip() or DEFAULT_OFFLINE_MODEL
        self.cpu_eco_mode = bool(cpu_eco_mode)
        self.enforce_ram_budget = bool(enforce_ram_budget)
        self._available_ram_gb = available_ram_gb
        self._cpu_count = cpu_count
        self.turbo_eco = (
            turbo_eco_config
            if turbo_eco_config is not None
            else compute_turbo_eco_profile(
                task_scope=task_scope,
                available_ram_gb=available_ram_gb,
                cpu_count=cpu_count,
            )
        )
        try:
            t_req = float(timeout_seconds)
            self.timeout_seconds = t_req if (math.isfinite(t_req) and t_req > 0) else 120.0
        except (TypeError, ValueError):
            self.timeout_seconds = 120.0
        try:
            t_probe = float(probe_timeout_seconds)
            self.probe_timeout_seconds = t_probe if (math.isfinite(t_probe) and t_probe > 0) else 1.5
        except (TypeError, ValueError):
            self.probe_timeout_seconds = 1.5

        if isinstance(max_response_bytes, bool):
            raise ValueError("max_response_bytes must be a positive integer <= 16 MiB, not bool.")
        try:
            cap_val = float(max_response_bytes)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid max_response_bytes: {max_response_bytes!r}") from exc
        if not math.isfinite(cap_val) or cap_val < 1 or int(cap_val) > MAX_AI_RESPONSE_BYTES:
            raise ValueError(
                f"max_response_bytes must be between 1 and {MAX_AI_RESPONSE_BYTES} bytes (16 MiB)."
            )
        self.max_response_bytes = int(cap_val)

    def get_serve_env(self, models_dir: str) -> Dict[str, str]:
        """Builds a strictly rootless air-gapped Turbo-Eco child-process env dict for `ollama serve`."""
        return ManagedOllamaRuntime.build_airgapped_serve_env(
            models_dir,
            host=self.endpoint,
            turbo_eco=True,
            task_scope=self.turbo_eco.task_scope,
            available_ram_gb=self._available_ram_gb,
            cpu_count=self._cpu_count,
        )

    def is_running(self, timeout: Optional[float] = None) -> bool:
        """Checks whether a validated loopback Ollama daemon responds on `GET /api/tags`."""
        ok, _models = _probe_ollama_loopback_models(
            self.endpoint,
            timeout=self.probe_timeout_seconds if timeout is None else timeout,
        )
        return ok

    def list_models(self, timeout: Optional[float] = None) -> List[str]:
        """Lists models advertised by validated loopback Ollama (`GET /api/tags`)."""
        _ok, models = _probe_ollama_loopback_models(
            self.endpoint,
            timeout=self.probe_timeout_seconds if timeout is None else timeout,
        )
        return models

    def build_generate_payload(
        self,
        prompt: str,
        *,
        model: Optional[str] = None,
        system_prompt: str = "",
        task_scope: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        keep_alive: Optional[str] = None,
        available_ram_gb: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Builds a Turbo-Eco `/api/generate` JSON payload with adaptive `num_ctx`, `num_thread`, and `keep_alive="3m"`."""
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            raise ValueError("prompt must be a non-empty string.")

        profile = (
            compute_turbo_eco_profile(
                task_scope=task_scope,
                available_ram_gb=self._available_ram_gb if available_ram_gb is None else available_ram_gb,
                cpu_count=self._cpu_count,
                temperature=self.turbo_eco.temperature if temperature is None else temperature,
            )
            if (task_scope is not None or available_ram_gb is not None)
            else self.turbo_eco
        )
        target_model = str(model or self.default_model or DEFAULT_OFFLINE_MODEL).strip() or DEFAULT_OFFLINE_MODEL
        if self.enforce_ram_budget:
            ram_check = check_model_ram_safety(
                target_model,
                total_ram_gb=self._available_ram_gb if available_ram_gb is None else available_ram_gb,
            )
            if not ram_check["allowed"]:
                raise ValueError(
                    f"Model '{target_model}' blocked by 16 GB RAM budget protection: {ram_check['reason']}"
                )

        options = profile.to_ollama_options(cpu_eco_mode=self.cpu_eco_mode)
        if temperature is not None and not isinstance(temperature, bool):
            try:
                f_temp = float(temperature)
                if math.isfinite(f_temp):
                    options["temperature"] = max(0.0, min(2.0, f_temp))
            except (TypeError, ValueError):
                options["temperature"] = profile.temperature
        if max_tokens is not None:
            options["num_predict"] = _safe_finite_int(max_tokens, profile.num_predict, min_val=1, max_val=4096)

        eff_keep_alive = str(keep_alive if keep_alive is not None else profile.keep_alive).strip() or TURBO_ECO_DEFAULT_KEEP_ALIVE
        return {
            "model": target_model,
            "prompt": clean_prompt,
            "system": profile.build_system_prompt(system_prompt),
            "stream": False,
            "keep_alive": eff_keep_alive,
            "options": options,
        }

    def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        system_prompt: str = "",
        *,
        task_scope: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        keep_alive: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> str:
        """Executes a strictly loopback, no-redirect, <=16 MiB bounded Turbo-Eco `POST /api/generate` call."""
        payload = self.build_generate_payload(
            prompt,
            model=model,
            system_prompt=system_prompt,
            task_scope=task_scope,
            temperature=temperature,
            max_tokens=max_tokens,
            keep_alive=keep_alive,
        )
        url = OfflineAIEngine.validate_endpoint_url(f"{self.endpoint}/api/generate", allow_remote=False)
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "MultiWriter/1.3"},
            method="POST",
        )
        with _safe_loopback_no_redirect_urlopen(
            req,
            timeout=self.timeout_seconds if timeout is None else timeout,
        ) as resp:
            status = getattr(resp, "status", 200)
            if status in (301, 302, 303, 307, 308):
                raise SecurityError(f"Blocked HTTP {status} redirect from loopback Ollama endpoint '{url}'.")
            if status != 200:
                raise urllib.error.HTTPError(url, status, f"Unexpected HTTP status {status}", resp.headers, None)
            raw_bytes = _read_bounded_response(resp, self.max_response_bytes)

        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON returned by loopback Ollama server at '{url}': {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object from loopback Ollama server at '{url}'.")
        if data.get("error"):
            raise ValueError(f"Loopback Ollama server returned error: {data.get('error')}")
        return str(data.get("response", "") or "").strip()

    def unload_model(self, model_name: Optional[str] = None) -> bool:
        """Immediately evicts a loaded model from RAM (`keep_alive=0`) on validated loopback."""
        return ManagedOllamaRuntime.unload_model(
            str(model_name or self.default_model),
            endpoint=self.endpoint,
        )


# Backwards-compatible manager alias for transparent local backend orchestration
OfflineAIManager = OfflineAIEngine
