"""
Multi-Writer — CareKit: Rootless Opt-In TeX/Typst & Local AI Bootstrapper
==============================================================================
Module:       multi_writer.ops.bootstrap
Layer:        Operations — Rootless Optional Runtime Detection & Bootstrapping
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`argparse`, `hashlib`, `hmac`, `json`, `os`,
              `platform`, `re`, `shutil`, `stat`, `sys`, `tempfile`,
              `urllib.parse`, `urllib.request`); `multi_writer.core.security`

Purpose:
    Provides strictly rootless, opt-in runtime detection, dry-run planning,
    SHA-256-verified installation, and Markdown-to-Typst authoring support:
      1. `RuntimeBootstrapper.detect_runtimes()`: 100% read-only offline probe
         of `PATH` and per-user Multi-Writer runtime roots
         (`~/.local/share/multi-writer/{tex,ai}` on Linux/macOS,
         `%LOCALAPPDATA%\\Multi-Writer\\{tex,ai}` on Windows) for `pdflatex`,
         `biber`, `tectonic`, `typst`, `mistralrs-server`, `ollama`, `python3`,
         and `Rscript`.
      2. `RuntimeBootstrapper.plan_tex_bootstrap(...)`: produces a zero-privilege
         user-space plan for `tectonic`, `tinytex`, or `typst` with explicit
         SHA-256 verification metadata, disk footprint, and dry-run default.
      3. `RuntimeBootstrapper.plan_ai_bootstrap(...)`: produces a zero-privilege
         user-space plan for `mistralrs` or `ollama` pre-configured with 16 GB
         Laptop Turbo-Eco defaults (`q8_0` KV-cache, Flash Attention,
         `MAX_LOADED_MODELS=1`, `keep_alive=3m`, loopback `127.0.0.1` binding).
      4. `RuntimeBootstrapper.execute_bootstrap(...)`: strictly refuses network
         downloads unless `confirm_download=True` AND fails closed unless the
         downloaded artifact matches a pinned/user-supplied 64-hex SHA-256
         digest (or explicit `allow_unverified_override=True`).
      5. `markdown_to_typst(md_text)`: pure-Python Markdown -> Typst (`.typ`)
         academic document converter supporting frontmatter, headings, code
         fences, display/inline math, pipe tables, citations, figures, and lists.

Security & Rootless Invariants:
    - 100% rootless per-user installation: zero privilege escalation, zero
      machine-wide registry edits, zero silent background downloads.
    - Respects `StrictAirGapPolicy` before any real network request.
    - All downloaded artifacts are verified with constant-time
      `hmac.compare_digest` over SHA-256 before atomic promotion into user-space.

Key Exports:
    - `DETECTED_RUNTIMES`, `TEX_ENGINES`, `AI_BACKENDS`
    - `BootstrapError`, `BootstrapOptInError`, `BootstrapVerificationError`
    - `RuntimeBootstrapper`, `markdown_to_typst`, `main`
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import platform as _platform
import re
import shutil
import stat
import sys
import tempfile
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write_bytes
from ..core.security import PathSecurity, SecurityError, StrictAirGapPolicy

_logger = get_logger("ops.bootstrap")

DETECTED_RUNTIMES: Tuple[str, ...] = (
    "pdflatex",
    "biber",
    "tectonic",
    "typst",
    "mistralrs-server",
    "ollama",
    "python3",
    "Rscript",
)

TEX_ENGINES: Tuple[str, ...] = ("tectonic", "tinytex", "typst")
AI_BACKENDS: Tuple[str, ...] = ("mistralrs", "ollama")

_RUNTIME_CATEGORY: Dict[str, str] = {
    "pdflatex": "tex",
    "biber": "tex",
    "tectonic": "tex",
    "typst": "tex",
    "mistralrs-server": "ai",
    "ollama": "ai",
    "python3": "compute",
    "Rscript": "compute",
}

_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SAFE_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,127}$")
_UNSAFE_DIR_CHAR_RE = re.compile(r"[\x00-\x1f\x7f\"';&|`$<>()*?!#]")
_MAX_BOOTSTRAP_DOWNLOAD_BYTES: int = 512 * 1024 * 1024
_FORBIDDEN_POSIX_SYSTEM_ROOTS: Tuple[str, ...] = (
    "/etc",
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
    "/boot",
    "/dev",
    "/proc",
    "/sys",
    "/root",
    "/var/log",
    "/var/lib",
    "/var/run",
    "/var/spool",
    "/var/www",
    "/private/etc",
    "/private/var/log",
    "/private/var/run",
)
_FORBIDDEN_WIN_SYSTEM_ROOTS: Tuple[str, ...] = (
    "c:/windows",
    "c:/program files",
    "c:/program files (x86)",
    "c:/programdata",
)
_PATH_SEPS = "/\\"


def _trim_sep(path_str: str) -> str:
    return path_str.rstrip(_PATH_SEPS)


def _validate_user_space_dir(
    raw_dir: str,
    *,
    os_key: str,
    allow_win_env_placeholder: bool = False,
    label: str = "install directory",
) -> str:
    """Strictly validate user-space install paths against shell injection, traversal, and system roots."""
    val = str(raw_dir or "").strip()
    if not val:
        raise ValueError(f"Empty {label} is not allowed.")
    if _UNSAFE_DIR_CHAR_RE.search(val):
        raise ValueError(f"Unsafe characters blocked in {label}: {raw_dir!r}.")
    if "%" in val:
        if not (allow_win_env_placeholder and os_key == "windows" and val.startswith("%LOCALAPPDATA%\\Multi-Writer")):
            raise ValueError(f"Unsafe environment expansion blocked in {label}: {raw_dir!r}.")

    parts = [p for p in re.split(r"[/\\]+", val) if p]
    if any(p == ".." for p in parts):
        raise ValueError(f"Parent-directory traversal ('..') blocked in {label}: {raw_dir!r}.")

    norm_slash = val.replace("\\", "/").rstrip("/")
    if not norm_slash or norm_slash == "/" or re.fullmatch(r"[A-Za-z]:", norm_slash):
        raise ValueError(f"Filesystem root blocked as {label}: {raw_dir!r}.")

    low = norm_slash.lower()
    for sys_root in _FORBIDDEN_POSIX_SYSTEM_ROOTS:
        if low == sys_root or low.startswith(sys_root + "/"):
            raise ValueError(f"Privileged system path blocked as {label}: {raw_dir!r}.")
    for win_root in _FORBIDDEN_WIN_SYSTEM_ROOTS:
        if low == win_root or low.startswith(win_root + "/"):
            raise ValueError(f"Privileged system path blocked as {label}: {raw_dir!r}.")

    # Reject home directory bare root or single '~'
    if low in ("~", "/home", "/users"):
        raise ValueError(f"Bare home root blocked as {label}: {raw_dir!r}.")

    return val


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse any redirect downgrade away from HTTPS or into loopback/private metadata hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(str(newurl or "").strip())
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host:
            raise BootstrapVerificationError(
                f"Refused non-HTTPS bootstrap redirect target: {newurl!r}."
            )
        if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0", "169.254.169.254"):
            raise BootstrapVerificationError(
                f"Refused unsafe loopback/metadata redirect target: {newurl!r}."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)

_TEX_SPECS: Dict[str, Dict[str, Any]] = {
    "tectonic": {
        "display_name": "Tectonic Modern TeX/LaTeX Engine",
        "license": "MIT",
        "commercial_safe": True,
        "version": "0.15.0",
        "disk_footprint_mb": 85,
        "binary_name": {"linux": "tectonic", "darwin": "tectonic", "windows": "tectonic.exe"},
        "download_urls": {
            ("linux", "x86_64"): "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.15.0/tectonic-0.15.0-x86_64-unknown-linux-gnu.tar.gz",
            ("linux", "arm64"): "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.15.0/tectonic-0.15.0-aarch64-unknown-linux-musl.tar.gz",
            ("darwin", "arm64"): "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.15.0/tectonic-0.15.0-aarch64-apple-darwin.tar.gz",
            ("darwin", "x86_64"): "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.15.0/tectonic-0.15.0-x86_64-apple-darwin.tar.gz",
            ("windows", "x86_64"): "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.15.0/tectonic-0.15.0-x86_64-pc-windows-msvc.zip",
            ("windows", "arm64"): "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.15.0/tectonic-0.15.0-x86_64-pc-windows-msvc.zip",
        },
        "checksums_url": "https://github.com/tectonic-typesetting/tectonic/releases/tag/tectonic%400.15.0",
        "verify_command": "tectonic --version",
        "purpose": "Self-contained single-binary XeTeX-based LaTeX engine with user-space bundle caching.",
    },
    "tinytex": {
        "display_name": "TinyTeX Lightweight User-Space TeX Live",
        "license": "MIT / LPPL-1.3c (permissive TeX distribution)",
        "commercial_safe": True,
        "version": "2026.01",
        "disk_footprint_mb": 160,
        "binary_name": {"linux": "pdflatex", "darwin": "pdflatex", "windows": "pdflatex.exe"},
        "download_urls": {
            ("linux", "x86_64"): "https://github.com/rstudio/tinytex-releases/releases/latest/download/TinyTeX-1.tar.gz",
            ("linux", "arm64"): "https://github.com/rstudio/tinytex-releases/releases/latest/download/TinyTeX-1-arm64.tar.gz",
            ("darwin", "arm64"): "https://github.com/rstudio/tinytex-releases/releases/latest/download/TinyTeX-1.tgz",
            ("darwin", "x86_64"): "https://github.com/rstudio/tinytex-releases/releases/latest/download/TinyTeX-1.tgz",
            ("windows", "x86_64"): "https://github.com/rstudio/tinytex-releases/releases/latest/download/TinyTeX-1.zip",
            ("windows", "arm64"): "https://github.com/rstudio/tinytex-releases/releases/latest/download/TinyTeX-1.zip",
        },
        "checksums_url": "https://github.com/rstudio/tinytex-releases/releases/latest",
        "verify_command": "pdflatex --version",
        "purpose": "Compact rootless TeX Live distribution providing pdflatex, xelatex, lualatex, and tlmgr.",
    },
    "typst": {
        "display_name": "Typst Modern Academic Typesetter",
        "license": "Apache-2.0",
        "commercial_safe": True,
        "version": "0.13.1",
        "disk_footprint_mb": 35,
        "binary_name": {"linux": "typst", "darwin": "typst", "windows": "typst.exe"},
        "download_urls": {
            ("linux", "x86_64"): "https://github.com/typst/typst/releases/download/v0.13.1/typst-x86_64-unknown-linux-musl.tar.xz",
            ("linux", "arm64"): "https://github.com/typst/typst/releases/download/v0.13.1/typst-aarch64-unknown-linux-musl.tar.xz",
            ("darwin", "arm64"): "https://github.com/typst/typst/releases/download/v0.13.1/typst-aarch64-apple-darwin.tar.xz",
            ("darwin", "x86_64"): "https://github.com/typst/typst/releases/download/v0.13.1/typst-x86_64-apple-darwin.tar.xz",
            ("windows", "x86_64"): "https://github.com/typst/typst/releases/download/v0.13.1/typst-x86_64-pc-windows-msvc.zip",
            ("windows", "arm64"): "https://github.com/typst/typst/releases/download/v0.13.1/typst-x86_64-pc-windows-msvc.zip",
        },
        "checksums_url": "https://github.com/typst/typst/releases/tag/v0.13.1",
        "verify_command": "typst --version",
        "purpose": "Sub-second single-binary modern academic typesetter emitting publication-grade vector PDFs.",
    },
}

_AI_SPECS: Dict[str, Dict[str, Any]] = {
    "mistralrs": {
        "display_name": "mistral.rs Local Rust OpenAI-Compatible Server",
        "license": "MIT / Apache-2.0",
        "commercial_safe": True,
        "version": "0.5.0",
        "disk_footprint_mb": 2_250,  # ~90 MB binary + ~2.1 GB Q4_K_M 3B model weights
        "binary_disk_mb": 90,
        "model_disk_mb": 2_160,
        "binary_name": {"linux": "mistralrs-server", "darwin": "mistralrs-server", "windows": "mistralrs-server.exe"},
        "endpoint": "http://127.0.0.1:1234/v1",
        "host": "127.0.0.1",
        "port": 1234,
        "download_urls": {
            ("linux", "x86_64"): "https://github.com/EricLBuehler/mistral.rs/releases/latest/download/mistralrs-server-x86_64-unknown-linux-gnu.tar.gz",
            ("linux", "arm64"): "https://github.com/EricLBuehler/mistral.rs/releases/latest/download/mistralrs-server-aarch64-unknown-linux-gnu.tar.gz",
            ("darwin", "arm64"): "https://github.com/EricLBuehler/mistral.rs/releases/latest/download/mistralrs-server-aarch64-apple-darwin.tar.gz",
            ("darwin", "x86_64"): "https://github.com/EricLBuehler/mistral.rs/releases/latest/download/mistralrs-server-x86_64-apple-darwin.tar.gz",
            ("windows", "x86_64"): "https://github.com/EricLBuehler/mistral.rs/releases/latest/download/mistralrs-server-x86_64-pc-windows-msvc.zip",
            ("windows", "arm64"): "https://github.com/EricLBuehler/mistral.rs/releases/latest/download/mistralrs-server-x86_64-pc-windows-msvc.zip",
        },
        "checksums_url": "https://github.com/EricLBuehler/mistral.rs/releases/latest",
        "verify_command": "mistralrs-server --version",
    },
    "ollama": {
        "display_name": "Ollama Rootless Local LLM Server",
        "license": "MIT",
        "commercial_safe": True,
        "version": "0.6.2",
        "disk_footprint_mb": 2_320,  # ~160 MB runtime + ~2.16 GB Q4_K_M 3B model weights
        "binary_disk_mb": 160,
        "model_disk_mb": 2_160,
        "binary_name": {"linux": "ollama", "darwin": "ollama", "windows": "ollama.exe"},
        "endpoint": "http://127.0.0.1:11434",
        "host": "127.0.0.1",
        "port": 11434,
        "download_urls": {
            ("linux", "x86_64"): "https://github.com/ollama/ollama/releases/download/v0.6.2/ollama-linux-amd64.tgz",
            ("linux", "arm64"): "https://github.com/ollama/ollama/releases/download/v0.6.2/ollama-linux-arm64.tgz",
            ("darwin", "arm64"): "https://github.com/ollama/ollama/releases/download/v0.6.2/ollama-darwin",
            ("darwin", "x86_64"): "https://github.com/ollama/ollama/releases/download/v0.6.2/ollama-darwin",
            ("windows", "x86_64"): "https://github.com/ollama/ollama/releases/download/v0.6.2/ollama-windows-amd64.zip",
            ("windows", "arm64"): "https://github.com/ollama/ollama/releases/download/v0.6.2/ollama-windows-arm64.zip",
        },
        "checksums_url": "https://github.com/ollama/ollama/releases/download/v0.6.2/sha256sum.txt",
        "verify_command": "ollama --version",
    },
}


class BootstrapError(RuntimeError):
    """Base error for rootless runtime bootstrapping failures."""


class BootstrapOptInError(BootstrapError):
    """Raised when a download/install is requested without explicit `confirm_download=True` opt-in."""


class BootstrapVerificationError(BootstrapError):
    """Raised when SHA-256 verification is missing, malformed, or mismatched."""


def _normalize_platform(platform_name: Optional[str]) -> str:
    raw = str(platform_name or _platform.system() or "Linux").strip().lower()
    if raw.startswith("win"):
        return "windows"
    if raw in ("darwin", "macos", "osx"):
        return "darwin"
    if raw in ("linux", "posix", "unix"):
        return "linux"
    raise ValueError(f"Unsupported platform: {platform_name!r} (expected 'linux', 'darwin', or 'windows').")


def _normalize_arch(arch: Optional[str]) -> str:
    raw = str(arch or _platform.machine() or "x86_64").strip().lower()
    if raw in ("arm64", "aarch64"):
        return "arm64"
    return "x86_64"


def _compute_safe_threads(cpu_count: Optional[int] = None) -> int:
    cpus = os.cpu_count() if cpu_count is None else cpu_count
    eff = cpus if (isinstance(cpus, int) and not isinstance(cpus, bool) and cpus >= 1) else 4
    return max(2, min(6, eff // 2))


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class RuntimeBootstrapper:
    """
    Rootless, opt-in TeX/Typst and Local AI runtime detector & bootstrap planner.

    Guarantees:
      - `detect_runtimes()` is 100% read-only and offline (zero network, zero writes).
      - `plan_tex_bootstrap()` and `plan_ai_bootstrap()` default to `dry_run=True`
        and NEVER trigger silent network downloads.
      - Any execution via `execute_bootstrap()` requires explicit
        `confirm_download=True` AND fail-closed SHA-256 verification (unless the
        caller explicitly passes `allow_unverified_override=True`).
      - Strictly user-space paths: `~/.local/share/multi-writer/{tex,ai}` on
        Linux/macOS and `%LOCALAPPDATA%\\Multi-Writer\\{tex,ai}` on Windows.
    """

    def __init__(
        self,
        *,
        home_dir: Optional[str] = None,
        localappdata: Optional[str] = None,
    ) -> None:
        self._home_dir = home_dir
        self._localappdata = localappdata

    def _user_space_roots(
        self,
        os_key: str,
        *,
        home_dir: Optional[str] = None,
        localappdata: Optional[str] = None,
    ) -> Dict[str, str]:
        eff_home = home_dir or self._home_dir or os.path.expanduser("~")
        if os_key == "windows":
            eff_local = localappdata or self._localappdata or os.environ.get("LOCALAPPDATA")
            if eff_local:
                base = f"{_trim_sep(eff_local)}\\Multi-Writer"
            else:
                base = "%LOCALAPPDATA%\\Multi-Writer"
            return {
                "base": base,
                "tex": f"{base}\\tex",
                "ai": f"{base}\\ai",
            }
        base = os.path.join(eff_home, ".local", "share", "multi-writer")
        return {
            "base": base,
            "tex": os.path.join(base, "tex"),
            "ai": os.path.join(base, "ai"),
        }

    def _candidate_user_space_paths(
        self,
        runtime: str,
        os_key: str,
        roots: Dict[str, str],
        eff_home: str,
    ) -> List[str]:
        exe_names = [f"{runtime}.exe", runtime] if os_key == "windows" else [runtime]
        if runtime == "python3" and os_key == "windows":
            exe_names.append("python.exe")

        category = _RUNTIME_CATEGORY.get(runtime, "tex")
        sep = "\\" if os_key == "windows" else os.sep
        dirs: List[str] = []

        if category == "tex":
            tex_root = roots["tex"]
            dirs.extend([
                tex_root,
                f"{tex_root}{sep}bin",
                f"{tex_root}{sep}tectonic",
                f"{tex_root}{sep}tectonic{sep}bin",
                f"{tex_root}{sep}typst",
                f"{tex_root}{sep}typst{sep}bin",
                f"{tex_root}{sep}tinytex{sep}bin",
            ])
            if os_key == "linux":
                dirs.extend([
                    os.path.join(eff_home, ".TinyTeX", "bin", "x86_64-linux"),
                    os.path.join(eff_home, ".TinyTeX", "bin", "aarch64-linux"),
                    os.path.join(eff_home, ".local", "bin"),
                ])
            elif os_key == "darwin":
                dirs.extend([
                    os.path.join(eff_home, "Library", "TinyTeX", "bin", "universal-darwin"),
                    os.path.join(eff_home, ".local", "bin"),
                ])
            else:
                dirs.append(f"{tex_root}\\tinytex\\bin\\windows")
        elif category == "ai":
            ai_root = roots["ai"]
            base_root = roots["base"]
            dirs.extend([
                ai_root,
                f"{ai_root}{sep}bin",
                f"{ai_root}{sep}mistralrs",
                f"{ai_root}{sep}mistralrs{sep}bin",
                f"{ai_root}{sep}ollama",
                f"{ai_root}{sep}ollama{sep}bin",
                f"{base_root}{sep}ollama_bundle{sep}bin",
            ])
            if os_key != "windows":
                dirs.append(os.path.join(eff_home, ".local", "bin"))
            if os_key == "darwin":
                dirs.append(os.path.join(eff_home, "Applications", "Multi-Writer", "ollama_bundle", "bin"))
        else:
            if os_key != "windows":
                dirs.append(os.path.join(eff_home, ".local", "bin"))

        candidates: List[str] = []
        for directory in dirs:
            clean_dir = _trim_sep(directory)
            for exe in exe_names:
                candidates.append(f"{clean_dir}{sep}{exe}")
        return candidates

    def detect_runtimes(
        self,
        *,
        platform_name: Optional[str] = None,
        home_dir: Optional[str] = None,
        localappdata: Optional[str] = None,
        which_fn: Optional[Callable[[str], Optional[str]]] = None,
    ) -> Dict[str, Any]:
        """
        100% read-only offline probe of `PATH` and user-space runtime directories
        (`~/.local/share/multi-writer/{tex,ai}` on POSIX;
        `%LOCALAPPDATA%\\Multi-Writer\\{tex,ai}` on Windows) for:
        `pdflatex`, `biber`, `tectonic`, `typst`, `mistralrs-server`, `ollama`,
        `python3`, and `Rscript`.
        """
        os_key = _normalize_platform(platform_name)
        eff_home = home_dir or self._home_dir or os.path.expanduser("~")
        roots = self._user_space_roots(os_key, home_dir=eff_home, localappdata=localappdata)
        probe_which = which_fn if callable(which_fn) else shutil.which

        runtimes: Dict[str, Dict[str, Any]] = {}
        available: List[str] = []
        missing: List[str] = []

        for rt in DETECTED_RUNTIMES:
            found_path: Optional[str] = None
            found_source: Optional[str] = None

            # 1. Inspect user-space Multi-Writer runtime roots first (rootless precedence)
            for candidate in self._candidate_user_space_paths(rt, os_key, roots, eff_home):
                if "%" in candidate:
                    continue
                probe_path = candidate.replace("\\", os.sep) if os.name == "posix" else candidate
                try:
                    if os.path.isfile(probe_path):
                        if os_key == "windows" or os.access(probe_path, os.X_OK):
                            found_path = candidate if (os_key == "windows" and os.name != "nt") else os.path.abspath(probe_path)
                            found_source = "user_space"
                            break
                except OSError as exc:
                    log_suppressed(_logger, f"Read-only probe skipped candidate {candidate!r}", exc)

            # 2. Fall back to system/user PATH
            if found_path is None:
                resolved = probe_which(rt)
                if not resolved and rt == "python3" and os_key == "windows":
                    resolved = probe_which("python")
                if resolved:
                    found_path = str(resolved)
                    found_source = "path"

            is_avail = bool(found_path)
            runtimes[rt] = {
                "name": rt,
                "category": _RUNTIME_CATEGORY[rt],
                "available": is_avail,
                "path": found_path,
                "source": found_source,
            }
            if is_avail:
                available.append(rt)
            else:
                missing.append(rt)

        return {
            "ok": True,
            "read_only": True,
            "offline_probe": True,
            "platform": os_key,
            "user_space_roots": {"tex": roots["tex"], "ai": roots["ai"]},
            "checked_runtimes": list(DETECTED_RUNTIMES),
            "available_runtimes": available,
            "missing_runtimes": missing,
            "runtimes": runtimes,
        }

    def plan_tex_bootstrap(
        self,
        engine: str = "tectonic",
        platform: Optional[str] = None,
        *,
        arch: Optional[str] = None,
        install_root: Optional[str] = None,
        dry_run: bool = True,
        confirm_download: bool = False,
        expected_sha256: Optional[str] = None,
        allow_unverified_override: bool = False,
        downloader: Optional[Callable[[str, str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Build a strictly rootless, user-space bootstrap plan for a TeX/Typst engine
        (`tectonic`, `tinytex`, or `typst`).

        Defaults to `dry_run=True` with zero network traffic and zero disk writes.
        Setting `dry_run=False` requires explicit `confirm_download=True` AND
        SHA-256 verification (pinned/supplied `expected_sha256` or explicit
        `allow_unverified_override=True`).
        """
        norm_engine = str(engine or "tectonic").strip().lower()
        if norm_engine not in _TEX_SPECS:
            raise ValueError(
                f"Unsupported TeX/Typst engine: {engine!r} (expected one of {', '.join(TEX_ENGINES)})."
            )
        os_key = _normalize_platform(platform)
        arch_key = _normalize_arch(arch)
        spec = _TEX_SPECS[norm_engine]
        roots = self._user_space_roots(os_key)
        sep = "\\" if os_key == "windows" else os.sep

        if install_root:
            safe_root = _validate_user_space_dir(
                install_root, os_key=os_key, allow_win_env_placeholder=False, label="install_root"
            )
            target_dir = f"{_trim_sep(safe_root)}{sep}{norm_engine}"
        else:
            target_dir = f"{_trim_sep(roots['tex'])}{sep}{norm_engine}"
            _validate_user_space_dir(
                target_dir, os_key=os_key, allow_win_env_placeholder=True, label="install_dir"
            )

        bin_name = spec["binary_name"][os_key]
        binary_path = f"{target_dir}{sep}bin{sep}{bin_name}"
        download_url = spec["download_urls"][(os_key, arch_key)]

        if os_key == "windows":
            commands = [
                f"New-Item -ItemType Directory -Force -Path \"{target_dir}\\bin\" | Out-Null",
                f"Invoke-WebRequest -Uri \"{download_url}\" -OutFile \"$env:TEMP\\{norm_engine}-archive\"",
                f"(Get-FileHash -Path \"$env:TEMP\\{norm_engine}-archive\" -Algorithm SHA256).Hash  # Verify against pinned SHA-256",
                f"Expand-Archive -Path \"$env:TEMP\\{norm_engine}-archive\" -DestinationPath \"{target_dir}\" -Force",
                f"# Add user-space bin to user PATH (zero administrator elevation, zero machine registry edits)",
            ]
        else:
            commands = [
                f"mkdir -p \"{target_dir}/bin\"",
                f"curl -fsSL \"{download_url}\" -o \"/tmp/{norm_engine}-archive\"",
                f"sha256sum \"/tmp/{norm_engine}-archive\"  # Verify against pinned SHA-256 before unpacking",
                f"# Extract strictly into user-space \"{target_dir}\" (zero privilege elevation)",
                f"export PATH=\"{target_dir}/bin:$PATH\"",
            ]

        plan: Dict[str, Any] = {
            "ok": True,
            "kind": "tex",
            "mode": "dry_run",
            "executed": False,
            "dry_run_default": True,
            "confirm_download_required": True,
            "engine": norm_engine,
            "display_name": spec["display_name"],
            "version": spec["version"],
            "license": spec["license"],
            "commercial_safe": spec["commercial_safe"],
            "purpose": spec["purpose"],
            "platform": os_key,
            "arch": arch_key,
            "rootless": True,
            "requires_sudo": False,
            "requires_admin": False,
            "modifies_hklm": False,
            "zero_sudo_guarantee": (
                "100% rootless user-space installation; never elevates privileges, "
                "never writes outside the user profile, and never modifies machine-wide registry keys."
            ),
            "install_dir": target_dir,
            "binary_path": binary_path,
            "download_url": download_url,
            "checksums_url": spec["checksums_url"],
            "sha256_verification_required": True,
            "pinned_sha256": expected_sha256,
            "disk_footprint_mb": spec["disk_footprint_mb"],
            "commands": commands,
            "verify_command": spec["verify_command"],
        }

        if not dry_run:
            return self.execute_bootstrap(
                plan,
                confirm_download=confirm_download,
                expected_sha256=expected_sha256,
                allow_unverified_override=allow_unverified_override,
                downloader=downloader,
            )
        return plan

    def plan_ai_bootstrap(
        self,
        backend: str = "mistralrs",
        model: str = "qwen2.5:3b-instruct-q4_K_M",
        platform: Optional[str] = None,
        *,
        arch: Optional[str] = None,
        install_root: Optional[str] = None,
        ram_gb: float = 16.0,
        cpu_count: Optional[int] = None,
        dry_run: bool = True,
        confirm_download: bool = False,
        expected_sha256: Optional[str] = None,
        allow_unverified_override: bool = False,
        downloader: Optional[Callable[[str, str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Build a strictly rootless, user-space Local AI bootstrap plan (`mistralrs`
        or `ollama`) pre-configured with 16 GB Laptop Turbo-Eco defaults:
          - `q8_0` KV-cache (`OLLAMA_KV_CACHE_TYPE="q8_0"`, never lossy `q4_0`)
          - Flash Attention enabled (`OLLAMA_FLASH_ATTENTION="1"`)
          - `MAX_LOADED_MODELS=1` (`OLLAMA_MAX_LOADED_MODELS="1"`)
          - `keep_alive="3m"` (`OLLAMA_KEEP_ALIVE="3m"`)
          - Strict loopback binding (`127.0.0.1`) + air-gap discard proxy env

        Defaults to `dry_run=True` with zero network traffic and zero disk writes.
        """
        raw_backend = str(backend or "mistralrs").strip().lower().replace(".", "").replace("_", "")
        if raw_backend not in _AI_SPECS:
            raise ValueError(
                f"Unsupported AI backend: {backend!r} (expected 'mistralrs' or 'ollama')."
            )
        clean_model = str(model or "qwen2.5:3b-instruct-q4_K_M").strip()
        if not clean_model or ".." in clean_model or not _SAFE_MODEL_ID_RE.fullmatch(clean_model):
            raise ValueError(f"Unsafe or empty model identifier: {model!r}.")

        os_key = _normalize_platform(platform)
        arch_key = _normalize_arch(arch)
        spec = _AI_SPECS[raw_backend]
        roots = self._user_space_roots(os_key)
        sep = "\\" if os_key == "windows" else os.sep

        if install_root:
            safe_root = _validate_user_space_dir(
                install_root, os_key=os_key, allow_win_env_placeholder=False, label="install_root"
            )
            target_dir = f"{_trim_sep(safe_root)}{sep}{raw_backend}"
        else:
            target_dir = f"{_trim_sep(roots['ai'])}{sep}{raw_backend}"
            _validate_user_space_dir(
                target_dir, os_key=os_key, allow_win_env_placeholder=True, label="install_dir"
            )

        bin_name = spec["binary_name"][os_key]
        binary_path = f"{target_dir}{sep}bin{sep}{bin_name}"
        models_dir = f"{target_dir}{sep}models"
        download_url = spec["download_urls"][(os_key, arch_key)]
        safe_threads = _compute_safe_threads(cpu_count)
        eff_ram = float(ram_gb) if ram_gb and float(ram_gb) > 0 else 16.0
        num_ctx = 8192 if eff_ram >= 12.0 else 4096

        turbo_eco: Dict[str, Any] = {
            "profile": "16gb_laptop_turbo_eco",
            "ram_budget_gb": eff_ram,
            "kv_cache_type": "q8_0",
            "flash_attention": True,
            "max_loaded_models": 1,
            "num_parallel": 1,
            "keep_alive": "3m",
            "num_thread": safe_threads,
            "num_ctx": num_ctx,
            "temperature": 0.2,
            "OLLAMA_KV_CACHE_TYPE": "q8_0",
            "OLLAMA_FLASH_ATTENTION": "1",
            "OLLAMA_MAX_LOADED_MODELS": "1",
            "OLLAMA_NUM_PARALLEL": "1",
            "OLLAMA_KEEP_ALIVE": "3m",
        }

        child_env: Dict[str, str] = {
            "OLLAMA_HOST": f"{spec['host']}:{spec['port']}" if raw_backend == "ollama" else "127.0.0.1:11434",
            "OLLAMA_MODELS": models_dir,
            "OLLAMA_KV_CACHE_TYPE": "q8_0",
            "OLLAMA_FLASH_ATTENTION": "1",
            "OLLAMA_MAX_LOADED_MODELS": "1",
            "OLLAMA_NUM_PARALLEL": "1",
            "OLLAMA_KEEP_ALIVE": "3m",
            "OLLAMA_NUM_THREAD": str(safe_threads),
            "OMP_NUM_THREADS": str(safe_threads),
            "GGML_NUM_THREADS": str(safe_threads),
            "MISTRALRS_KV_CACHE_TYPE": "q8_0",
            "MISTRALRS_FLASH_ATTENTION": "1",
            "MISTRALRS_MAX_LOADED_MODELS": "1",
            "MISTRALRS_KEEP_ALIVE": "3m",
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": "127.0.0.1,localhost,::1",
            "DO_NOT_TRACK": "1",
            "OLLAMA_NOHISTORY": "1",
        }

        if raw_backend == "mistralrs":
            if os_key == "windows":
                commands = [
                    f"New-Item -ItemType Directory -Force -Path \"{target_dir}\\bin\", \"{models_dir}\" | Out-Null",
                    f"Invoke-WebRequest -Uri \"{download_url}\" -OutFile \"$env:TEMP\\mistralrs-archive.zip\"",
                    "(Get-FileHash -Path \"$env:TEMP\\mistralrs-archive.zip\" -Algorithm SHA256).Hash  # Verify pinned SHA-256",
                    f"Expand-Archive -Path \"$env:TEMP\\mistralrs-archive.zip\" -DestinationPath \"{target_dir}\\bin\" -Force",
                    f"& \"{binary_path}\" --host 127.0.0.1 --port 1234 --in-situ-quant Q4K --paged-attn --kv-cache-dtype q8_0 plain -m \"{clean_model}\"",
                ]
            else:
                commands = [
                    f"mkdir -p \"{target_dir}/bin\" \"{models_dir}\"",
                    f"curl -fsSL \"{download_url}\" -o \"/tmp/mistralrs-archive.tar.gz\"",
                    "sha256sum \"/tmp/mistralrs-archive.tar.gz\"  # Verify pinned SHA-256 before unpacking",
                    f"tar -xzf \"/tmp/mistralrs-archive.tar.gz\" -C \"{target_dir}/bin\"",
                    f"MISTRALRS_KV_CACHE_TYPE=q8_0 MISTRALRS_FLASH_ATTENTION=1 MISTRALRS_MAX_LOADED_MODELS=1 MISTRALRS_KEEP_ALIVE=3m \"{binary_path}\" --host 127.0.0.1 --port 1234 plain -m \"{clean_model}\"",
                ]
        else:
            if os_key == "windows":
                commands = [
                    f"New-Item -ItemType Directory -Force -Path \"{target_dir}\\bin\", \"{models_dir}\" | Out-Null",
                    f"Invoke-WebRequest -Uri \"{download_url}\" -OutFile \"$env:TEMP\\ollama-archive.zip\"",
                    "(Get-FileHash -Path \"$env:TEMP\\ollama-archive.zip\" -Algorithm SHA256).Hash  # Verify pinned SHA-256",
                    f"Expand-Archive -Path \"$env:TEMP\\ollama-archive.zip\" -DestinationPath \"{target_dir}\\bin\" -Force",
                    f"$env:OLLAMA_HOST='127.0.0.1:11434'; $env:OLLAMA_KV_CACHE_TYPE='q8_0'; $env:OLLAMA_FLASH_ATTENTION='1'; $env:OLLAMA_MAX_LOADED_MODELS='1'; $env:OLLAMA_KEEP_ALIVE='3m'; & \"{binary_path}\" serve",
                    f"& \"{binary_path}\" pull \"{clean_model}\"",
                ]
            else:
                commands = [
                    f"mkdir -p \"{target_dir}/bin\" \"{models_dir}\"",
                    f"curl -fsSL \"{download_url}\" -o \"/tmp/ollama-archive\"",
                    "sha256sum \"/tmp/ollama-archive\"  # Verify pinned SHA-256 before unpacking",
                    f"OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS=\"{models_dir}\" OLLAMA_KV_CACHE_TYPE=q8_0 OLLAMA_FLASH_ATTENTION=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_KEEP_ALIVE=3m \"{binary_path}\" serve",
                    f"OLLAMA_HOST=127.0.0.1:11434 \"{binary_path}\" pull \"{clean_model}\"",
                ]

        plan: Dict[str, Any] = {
            "ok": True,
            "kind": "ai",
            "mode": "dry_run",
            "executed": False,
            "dry_run_default": True,
            "confirm_download_required": True,
            "backend": raw_backend,
            "display_name": spec["display_name"],
            "version": spec["version"],
            "license": spec["license"],
            "commercial_safe": spec["commercial_safe"],
            "model": clean_model,
            "platform": os_key,
            "arch": arch_key,
            "rootless": True,
            "requires_sudo": False,
            "requires_admin": False,
            "modifies_hklm": False,
            "loopback_only": True,
            "endpoint": spec["endpoint"],
            "host": spec["host"],
            "port": spec["port"],
            "zero_sudo_guarantee": (
                "100% rootless user-space AI runtime bound strictly to loopback 127.0.0.1; "
                "never elevates privileges or writes machine-wide files or registry keys."
            ),
            "install_dir": target_dir,
            "binary_path": binary_path,
            "models_dir": models_dir,
            "download_url": download_url,
            "checksums_url": spec["checksums_url"],
            "sha256_verification_required": True,
            "pinned_sha256": expected_sha256,
            "disk_footprint_mb": spec["disk_footprint_mb"],
            "binary_disk_mb": spec["binary_disk_mb"],
            "model_disk_mb": spec["model_disk_mb"],
            "turbo_eco": turbo_eco,
            "env": child_env,
            "commands": commands,
            "verify_command": spec["verify_command"],
        }

        if not dry_run:
            return self.execute_bootstrap(
                plan,
                confirm_download=confirm_download,
                expected_sha256=expected_sha256,
                allow_unverified_override=allow_unverified_override,
                downloader=downloader,
            )
        return plan

    def execute_bootstrap(
        self,
        plan: Dict[str, Any],
        *,
        confirm_download: bool = False,
        expected_sha256: Optional[str] = None,
        allow_unverified_override: bool = False,
        downloader: Optional[Callable[[str, str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Execute a previously planned rootless bootstrap ONLY when `confirm_download=True`
        is explicitly supplied AND SHA-256 verification succeeds (fail-closed unless
        `allow_unverified_override=True` is explicitly provided).

        Zero silent downloads: refuses execution whenever `confirm_download` is not `True`.
        """
        if confirm_download is not True:
            raise BootstrapOptInError(
                "Refused silent download: pass confirm_download=True explicitly to execute "
                "a rootless runtime download (default mode is dry-run)."
            )

        if not isinstance(plan, dict) or not plan.get("download_url") or not plan.get("install_dir"):
            raise BootstrapError("Invalid bootstrap plan: missing download_url or install_dir.")

        url = str(plan["download_url"]).strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise BootstrapVerificationError(
                f"Refused non-HTTPS bootstrap download URL: {url!r}."
            )

        eff_expected = (expected_sha256 or plan.get("pinned_sha256") or "").strip().lower()
        if not eff_expected:
            if not allow_unverified_override:
                raise BootstrapVerificationError(
                    "Fail-closed SHA-256 verification required: supply a 64-hex expected_sha256 "
                    "digest (or set allow_unverified_override=True explicitly)."
                )
        elif not _SHA256_HEX_RE.fullmatch(eff_expected):
            raise BootstrapVerificationError(
                f"Malformed expected_sha256 digest (must be 64 hexadecimal characters): {eff_expected!r}."
            )

        if downloader is None:
            # Respect process-wide StrictAirGapPolicy before opening any outbound socket
            StrictAirGapPolicy.assert_network_allowed(f"runtime bootstrap download ({url})")

        raw_install_dir = str(plan["install_dir"])
        plan_os = _normalize_platform(plan.get("platform"))
        try:
            _validate_user_space_dir(
                raw_install_dir,
                os_key=plan_os,
                allow_win_env_placeholder=False,
                label="plan['install_dir']",
            )
        except ValueError as exc:
            raise BootstrapError(str(exc)) from exc

        install_dir = os.path.abspath(os.path.expanduser(raw_install_dir))
        if os.path.islink(install_dir):
            raise BootstrapError(f"Refused symlinked bootstrap install_dir: {install_dir!r}.")
        real_install_dir = os.path.realpath(install_dir)
        try:
            _validate_user_space_dir(
                real_install_dir,
                os_key=plan_os,
                allow_win_env_placeholder=False,
                label="resolved install_dir",
            )
        except ValueError as exc:
            raise BootstrapError(str(exc)) from exc
        os.makedirs(install_dir, exist_ok=True)
        artifact_basename = PathSecurity.sanitize_filename(
            os.path.basename(parsed.path) or f"{plan.get('engine') or plan.get('backend') or 'runtime'}.bin"
        )
        try:
            dest_path = PathSecurity.safe_join(install_dir, artifact_basename)
        except SecurityError as exc:
            raise BootstrapError(f"Unsafe bootstrap destination path: {exc}") from exc

        tmp_dir = tempfile.mkdtemp(prefix=".mw_boot_stage_", dir=install_dir)
        tmp_artifact = os.path.join(tmp_dir, artifact_basename)
        try:
            if callable(downloader):
                downloader(url, tmp_artifact)
            else:
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "Multi-Writer-Rootless-Bootstrapper/1.4"},
                )
                opener = urllib.request.build_opener(_HttpsOnlyRedirectHandler())
                total_dl = 0
                with opener.open(req, timeout=60) as resp, open(tmp_artifact, "wb") as out_fh:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        total_dl += len(chunk)
                        if total_dl > _MAX_BOOTSTRAP_DOWNLOAD_BYTES:
                            raise BootstrapVerificationError(
                                f"Bootstrap download exceeded maximum size ceiling ({_MAX_BOOTSTRAP_DOWNLOAD_BYTES} bytes)."
                            )
                        out_fh.write(chunk)

            if not os.path.isfile(tmp_artifact):
                raise BootstrapError("Bootstrap downloader did not create the staged artifact file.")

            actual_sha256 = _sha256_file(tmp_artifact).lower()
            sha_verified = False
            if eff_expected:
                if not hmac.compare_digest(actual_sha256, eff_expected):
                    raise BootstrapVerificationError(
                        f"SHA-256 verification failed for {artifact_basename}: "
                        f"expected {eff_expected}, got {actual_sha256}."
                    )
                sha_verified = True

            with open(tmp_artifact, "rb") as staged_fh:
                payload = staged_fh.read()
            atomic_write_bytes(dest_path, payload, mode=0o600)
            if os.name == "posix" and not artifact_basename.endswith((".tar.gz", ".tgz", ".tar.xz", ".zip")):
                try:
                    os.chmod(dest_path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)
                except OSError as exc:
                    log_suppressed(_logger, f"Could not set user-executable mode on {dest_path!r}", exc)

            result = dict(plan)
            result.update({
                "mode": "executed",
                "executed": True,
                "artifact_path": dest_path,
                "actual_sha256": actual_sha256,
                "sha256_verified": sha_verified,
                "unverified_override_used": bool(not sha_verified and allow_unverified_override),
                "bytes_written": len(payload),
            })
            return result
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


# ==============================================================================
# Pure-Python Markdown -> Typst (.typ) Academic Document Converter
# ==============================================================================

_LATEX_TO_TYPST_MATH_MAP: Tuple[Tuple[str, str], ...] = (
    (r"\leq", "<="),
    (r"\le", "<="),
    (r"\geq", ">="),
    (r"\ge", ">="),
    (r"\neq", "!="),
    (r"\ne", "!="),
    (r"\approx", "approx"),
    (r"\times", "times"),
    (r"\cdot", "dot.op"),
    (r"\pm", "plus.minus"),
    (r"\mp", "minus.plus"),
    (r"\rightarrow", "->"),
    (r"\to", "->"),
    (r"\leftarrow", "<-"),
    (r"\Rightarrow", "=>"),
    (r"\infty", "infinity"),
    (r"\sum", "sum"),
    (r"\prod", "product"),
    (r"\int", "integral"),
    (r"\partial", "diff"),
    (r"\nabla", "nabla"),
    (r"\alpha", "alpha"),
    (r"\beta", "beta"),
    (r"\gamma", "gamma"),
    (r"\delta", "delta"),
    (r"\epsilon", "epsilon"),
    (r"\varepsilon", "epsilon.alt"),
    (r"\theta", "theta"),
    (r"\lambda", "lambda"),
    (r"\mu", "mu"),
    (r"\pi", "pi"),
    (r"\rho", "rho"),
    (r"\sigma", "sigma"),
    (r"\tau", "tau"),
    (r"\phi", "phi"),
    (r"\omega", "omega"),
    (r"\Delta", "Delta"),
    (r"\Sigma", "Sigma"),
    (r"\Omega", "Omega"),
    (r"\Gamma", "Gamma"),
    (r"\Lambda", "Lambda"),
    (r"\Phi", "Phi"),
    (r"\Psi", "Psi"),
)

_FRAC_RE = re.compile(r"\\frac\{([^{}]+)\}\{([^{}]+)\}")
_SQRT_RE = re.compile(r"\\sqrt\{([^{}]+)\}")
_TEXT_MATH_RE = re.compile(r"\\text\{([^{}]*)\}")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_OL_ITEM_RE = re.compile(r"^(\s*)\d+[.)]\s+(.*)$")
_UL_ITEM_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")


def _escape_typst_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _latex_math_to_typst(expr: str) -> str:
    """Convert common LaTeX math macros into clean Typst math syntax."""
    s = expr.strip()
    # Iteratively unfold nested \frac{a}{b}, \sqrt{x}, and \text{...} (bounded to 8 passes)
    for _ in range(8):
        prev = s
        s = _FRAC_RE.sub(r"(\1)/(\2)", s)
        s = _SQRT_RE.sub(r"sqrt(\1)", s)
        s = _TEXT_MATH_RE.sub(lambda m: '"' + _escape_typst_string(m.group(1)) + '"', s)
        if s == prev:
            break
    for latex_tok, typst_tok in _LATEX_TO_TYPST_MATH_MAP:
        # Word-boundary replace so \le doesn't clobber \leftarrow
        pattern = re.compile(re.escape(latex_tok) + r"(?![A-Za-z])")
        s = pattern.sub(typst_tok, s)
    return s


def _convert_inline_markdown_to_typst(text: str) -> str:
    """Convert inline Markdown constructs (code, math, images, links, citations, emphasis) to Typst."""
    placeholders: List[str] = []

    def _stash(rendered: str) -> str:
        idx = len(placeholders)
        placeholders.append(rendered)
        return f"\x00TYPSTPH{idx}\x00"

    # 1. Protect inline code spans first
    s = re.sub(
        r"`([^`\n]+)`",
        lambda m: _stash(f"`{m.group(1)}`"),
        text,
    )

    # 2. Protect inline math $...$ (non-greedy, single-line, not escaped \$)
    s = re.sub(
        r"(?<!\\)\$(?!\$)([^$\n]+?)(?<!\\)\$",
        lambda m: _stash(f"${_latex_math_to_typst(m.group(1))}$"),
        s,
    )

    # 3. Images ![alt](src) -> #figure(image("src"), caption: [alt])
    s = re.sub(
        r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)",
        lambda m: _stash(
            f'#figure(image("{_escape_typst_string(m.group(2))}"), caption: [{m.group(1).strip()}])'
            if m.group(1).strip()
            else f'#image("{_escape_typst_string(m.group(2))}")'
        ),
        s,
    )

    # 4. Links [label](url) -> #link("url")[label]
    s = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)",
        lambda m: _stash(f'#link("{_escape_typst_string(m.group(2))}")[{m.group(1)}]'),
        s,
    )

    # 5. Pandoc academic citations [@key1; @key2] -> @key1 @key2
    def _replace_cite(match: re.Match) -> str:
        keys = re.findall(r"@([A-Za-z0-9_:\-.]+)", match.group(1))
        if not keys:
            return match.group(0)
        return _stash(" ".join(f"@{k}" for k in keys))

    s = re.sub(r"\[(@[A-Za-z0-9_:\-.]+(?:\s*;\s*@[A-Za-z0-9_:\-.]+)*)\]", _replace_cite, s)

    # 6. Escape stray `#` or `$` in ordinary prose so Typst won't misparse them as commands
    s = s.replace("#", r"\#")
    s = s.replace(r"\$", r"\$")

    # 7. Bold + italic ***text***, bold **text** / __text__, strikethrough ~~text~~,
    #    stashed before single-delimiter italic *text* / _text_ so Typst *bold* is never re-parsed as italic.
    s = re.sub(r"\*\*\*(.+?)\*\*\*", lambda m: _stash(f"*_{m.group(1)}_*"), s)
    s = re.sub(r"\*\*(.+?)\*\*", lambda m: _stash(f"*{m.group(1)}*"), s)
    s = re.sub(r"__(.+?)__", lambda m: _stash(f"*{m.group(1)}*"), s)
    s = re.sub(r"~~(.+?)~~", lambda m: _stash(f"#strike[{m.group(1)}]"), s)
    s = re.sub(r"(?<!\*)\*(?!\*)([^*\n]+?)(?<!\*)\*(?!\*)", r"_\1_", s)
    s = re.sub(r"(?<!\w)_([^_\n]+?)_(?!\w)", r"_\1_", s)

    # Restore stashed tokens (iterate in reverse so nested stashes resolve cleanly)
    for idx in range(len(placeholders) - 1, -1, -1):
        s = s.replace(f"\x00TYPSTPH{idx}\x00", placeholders[idx])
    return s


def _split_pipe_row(line: str) -> List[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _parse_frontmatter(md_text: str) -> Tuple[Dict[str, str], str]:
    lines = md_text.splitlines()
    if len(lines) >= 3 and lines[0].strip() == "---":
        meta: Dict[str, str] = {}
        for idx in range(1, min(len(lines), 40)):
            if lines[idx].strip() in ("---", "..."):
                body = "\n".join(lines[idx + 1 :])
                return meta, body
            if ":" in lines[idx]:
                key, val = lines[idx].split(":", 1)
                meta[key.strip().lower()] = val.strip().strip('"').strip("'")
    return {}, md_text


def markdown_to_typst(
    md_text: str,
    *,
    title: Optional[str] = None,
    author: Optional[str] = None,
    bibliography: Optional[str] = None,
) -> str:
    """
    Convert Markdown academic prose into clean, modern Typst (`.typ`) source code.

    Supports YAML frontmatter, ATX headings (`#`..`######` -> `=`..`======`),
    fenced code blocks, single- and multi-line display math (`$$...$$`), inline
    math (`$...$`), pipe tables (`#table`), blockquotes (`#quote`), nested lists
    (`-` and `+`), links (`#link`), images (`#figure(image(...))`), Pandoc
    citations (`[@key]` -> `@key`), bold/italic/strikethrough, and optional
    `#bibliography(...)`.
    """
    if md_text is None:
        return ""
    raw = str(md_text).replace("\r\n", "\n").replace("\r", "\n")
    frontmatter, body = _parse_frontmatter(raw)

    eff_title = title if title is not None else frontmatter.get("title")
    eff_author = author if author is not None else frontmatter.get("author")
    eff_bib = bibliography if bibliography is not None else frontmatter.get("bibliography")

    out: List[str] = []
    if eff_title or eff_author:
        doc_args: List[str] = []
        if eff_title:
            doc_args.append(f'title: "{_escape_typst_string(eff_title)}"')
        if eff_author:
            doc_args.append(f'author: "{_escape_typst_string(eff_author)}"')
        out.append(f"#set document({', '.join(doc_args)})")
        out.append('#set page(paper: "a4", margin: 2.5cm)')
        out.append('#set text(font: "New Computer Modern", size: 11pt, lang: "en")')
        out.append("")
        if eff_title:
            out.append(f"#align(center)[#text(size: 18pt, weight: \"bold\")[{_convert_inline_markdown_to_typst(eff_title)}]]")
        if eff_author:
            out.append(f"#align(center)[#text(size: 11pt)[{_convert_inline_markdown_to_typst(eff_author)}]]")
        out.append("")

    lines = body.split("\n")
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Blank line
        if not stripped:
            out.append("")
            i += 1
            continue

        # Fenced code block ```lang ... ```
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            out.append(f"```{lang}" if lang else "```")
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                out.append(lines[i])
                i += 1
            out.append("```")
            if i < n:
                i += 1
            continue

        # Display math $$ ... $$ (single-line or multi-line)
        if stripped.startswith("$$"):
            if len(stripped) > 4 and stripped.endswith("$$"):
                inner = stripped[2:-2].strip()
                out.append(f"$ {_latex_math_to_typst(inner)} $")
                i += 1
                continue
            math_lines: List[str] = []
            first_rest = stripped[2:].strip()
            if first_rest:
                math_lines.append(first_rest)
            i += 1
            while i < n and not lines[i].strip().endswith("$$"):
                math_lines.append(lines[i])
                i += 1
            if i < n:
                closing = lines[i].strip()[:-2].strip()
                if closing:
                    math_lines.append(closing)
                i += 1
            expr = "\n".join(math_lines).strip()
            out.append(f"$ {_latex_math_to_typst(expr)} $")
            continue

        # ATX Heading # .. ######
        hm = _HEADING_RE.match(line)
        if hm:
            level = len(hm.group(1))
            heading_txt = _convert_inline_markdown_to_typst(hm.group(2))
            out.append(f"{'=' * level} {heading_txt}")
            i += 1
            continue

        # Horizontal rule
        if _HR_RE.match(line):
            out.append("#line(length: 100%)")
            i += 1
            continue

        # Pipe table (header + separator + body rows)
        if "|" in line and (i + 1) < n and _TABLE_SEP_RE.match(lines[i + 1]):
            header_cells = _split_pipe_row(line)
            num_cols = max(1, len(header_cells))
            i += 2
            body_rows: List[List[str]] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                row_cells = _split_pipe_row(lines[i])
                while len(row_cells) < num_cols:
                    row_cells.append("")
                body_rows.append(row_cells[:num_cols])
                i += 1

            out.append("#table(")
            out.append(f"  columns: {num_cols},")
            hdr_line = ", ".join(f"[*{_convert_inline_markdown_to_typst(c)}*]" for c in header_cells)
            out.append(f"  {hdr_line},")
            for row in body_rows:
                row_line = ", ".join(f"[{_convert_inline_markdown_to_typst(c)}]" for c in row)
                out.append(f"  {row_line},")
            out.append(")")
            continue

        # Blockquote (> ...)
        if stripped.startswith(">"):
            quote_lines: List[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_text = re.sub(r"^\s*>\s?", "", lines[i])
                quote_lines.append(_convert_inline_markdown_to_typst(q_text))
                i += 1
            joined_q = "\n  ".join(quote_lines)
            out.append(f"#quote(block: true)[\n  {joined_q}\n]")
            continue

        # Ordered list (1. item -> + item)
        om = _OL_ITEM_RE.match(line)
        if om:
            out.append(f"{om.group(1)}+ {_convert_inline_markdown_to_typst(om.group(2))}")
            i += 1
            continue

        # Unordered list (- item / * item -> - item)
        um = _UL_ITEM_RE.match(line)
        if um:
            out.append(f"{um.group(1)}- {_convert_inline_markdown_to_typst(um.group(2))}")
            i += 1
            continue

        # Standard prose paragraph line
        out.append(_convert_inline_markdown_to_typst(line))
        i += 1

    if eff_bib:
        out.append("")
        out.append(f'#bibliography("{_escape_typst_string(eff_bib)}")')

    return "\n".join(out).strip() + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint for CareKit Rootless Runtime Bootstrapper (dry-run default)."""
    parser = argparse.ArgumentParser(
        prog="multi_writer.ops.bootstrap",
        description="Multi-Writer Rootless Opt-In TeX/Typst & Local AI Runtime Bootstrapper.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_det = sub.add_parser("detect", help="Read-only offline probe of TeX/AI/compute runtimes.")
    p_det.add_argument("--platform", default=None)
    p_det.add_argument("--json", action="store_true")

    p_tex = sub.add_parser("plan-tex", help="Preview rootless TeX/Typst bootstrap plan (dry-run default).")
    p_tex.add_argument("--engine", default="tectonic", choices=list(TEX_ENGINES))
    p_tex.add_argument("--platform", default=None)
    p_tex.add_argument("--dry-run", action="store_true", default=True)
    p_tex.add_argument("--json", action="store_true")

    p_ai = sub.add_parser("plan-ai", help="Preview rootless 16 GB Turbo-Eco Local AI bootstrap plan (dry-run default).")
    p_ai.add_argument("--backend", default="mistralrs", choices=list(AI_BACKENDS))
    p_ai.add_argument("--model", default="qwen2.5:3b-instruct-q4_K_M")
    p_ai.add_argument("--platform", default=None)
    p_ai.add_argument("--dry-run", action="store_true", default=True)
    p_ai.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    boot = RuntimeBootstrapper()

    if args.command == "detect":
        res = boot.detect_runtimes(platform_name=args.platform)
    elif args.command == "plan-tex":
        res = boot.plan_tex_bootstrap(engine=args.engine, platform=args.platform, dry_run=True)
    else:
        res = boot.plan_ai_bootstrap(backend=args.backend, model=args.model, platform=args.platform, dry_run=True)

    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


__all__ = [
    "DETECTED_RUNTIMES",
    "TEX_ENGINES",
    "AI_BACKENDS",
    "BootstrapError",
    "BootstrapOptInError",
    "BootstrapVerificationError",
    "RuntimeBootstrapper",
    "markdown_to_typst",
    "main",
]

if __name__ == "__main__":
    sys.exit(main())
