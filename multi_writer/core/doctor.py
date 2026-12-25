"""
Multi-Writer — HealthBeacon: Structured Error Catalog (MW-E001..MW-E020) & Doctor
==============================================================================
Module:       multi_writer.core.doctor
Layer:        Core — HealthBeacon Diagnostics & Remediation
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (dataclasses, datetime, io, json, os, platform, re,
              shutil, socket, sqlite3, sys, tempfile, zipfile);
              `multi_writer.core.{logging_utils,recovery,vault_privacy}`

Purpose:
    Provides HealthBeacon's offline reliability & self-troubleshooting subsystems:
      1. Structured Error Catalog (`MW-E001`..`MW-E020`) mapping machine-
         readable codes to plain-English causes and 1-step remediation hints.
      2. `MultiWriterDoctor`: checks Python, LGPLv3 PySide6, TeX engines,
         SQLite integrity, local AI loopback (`127.0.0.1`), RAM, disk space,
         and permissions; safely repairs stale lockfiles, orphaned `.tmp.*`
         files, and unfinished AnchorWAL WAL journals; and emits rootless
         optional-runtime guides and privacy-redacted diagnostic bundles.

Security & Rootless Invariants:
    - Strictly offline and rootless: `enforce_rootless_unprivileged` refuses
      elevated execution; local AI probe connects strictly to `127.0.0.1`.
    - Never deletes live-PID lockfiles or user manuscripts; corrupt archives
      are quarantined rather than destroyed; diagnostic exports pass SentinelScan
      redaction before `0o600` atomic writes.

Key Exports:
    - `StructuredErrorCode`, `PrivilegedExecutionError`, `ERROR_CATALOG`,
      `OPTIONAL_RUNTIMES`, `get_error_info`, `format_error`,
      `enforce_rootless_unprivileged`, `MultiWriterDoctor`,
      `build_optional_runtime_guide`, `format_optional_runtime_guide`, `main`
"""

from __future__ import annotations

import argparse
import ctypes
import datetime
import io
import json
import os
import platform
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
import time
import zipfile
import zlib
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .logging_utils import get_logger, log_suppressed
from .recovery import (
    WAL_JOURNAL_FILENAME,
    _fsync_directory,
    _is_orphaned_temp_filename,
    atomic_write_bytes,
    recover_project_wal,
    sweep_orphaned_temp_files,
)
from .vault_privacy import PrivacyPreflightScanner, ProjectPasswordGate

_logger = get_logger("core.doctor")

MAX_DOCTOR_ZIP_FILES: int = 4_000
MAX_DOCTOR_ZIP_MEMBER_BYTES: int = 50 * 1024 * 1024    # 50 MiB per member
MAX_DOCTOR_ZIP_TOTAL_BYTES: int = 100 * 1024 * 1024    # 100 MiB total uncompressed
MAX_DOCTOR_ZIP_COMPRESSION_RATIO: float = 100.0        # guard for entries > 256 KiB


def _verify_zip_archive_bounded(zip_path: str) -> Optional[str]:
    """
    Safely verify a ZIP/backup archive's member structure and CRCs under strict Zip-Bomb bounds.

    Pre-checks `zf.infolist()` against `MAX_DOCTOR_ZIP_FILES`, `MAX_DOCTOR_ZIP_MEMBER_BYTES`,
    `MAX_DOCTOR_ZIP_TOTAL_BYTES`, and `MAX_DOCTOR_ZIP_COMPRESSION_RATIO` BEFORE reading any
    compressed data, then stream-verifies CRCs in 64 KiB chunks under the cumulative byte budget.
    Returns `None` when healthy, or a plain-English failure reason string otherwise.
    """
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCTOR_ZIP_FILES:
                return (
                    f"Archive exceeds maximum safe entry count ({len(infos)} > {MAX_DOCTOR_ZIP_FILES})."
                )
            declared_total = 0
            for info in infos:
                if info.file_size > MAX_DOCTOR_ZIP_MEMBER_BYTES:
                    return (
                        f"Archive member `{info.filename}` exceeds safe size limit "
                        f"({info.file_size} > {MAX_DOCTOR_ZIP_MEMBER_BYTES} bytes; possible Zip-Bomb)."
                    )
                declared_total += max(0, info.file_size)
                if declared_total > MAX_DOCTOR_ZIP_TOTAL_BYTES:
                    return (
                        f"Archive uncompressed size exceeds safe total limit "
                        f"({declared_total} > {MAX_DOCTOR_ZIP_TOTAL_BYTES} bytes; possible Zip-Bomb)."
                    )
                if info.file_size > 256 * 1024:
                    if info.compress_size <= 0:
                        return f"Archive member `{info.filename}` has invalid compressed size (possible Zip-Bomb)."
                    ratio = info.file_size / float(info.compress_size)
                    if ratio > MAX_DOCTOR_ZIP_COMPRESSION_RATIO:
                        return (
                            f"Zip-Bomb suspected in archive member `{info.filename}` "
                            f"(compression ratio {ratio:.1f}x > {MAX_DOCTOR_ZIP_COMPRESSION_RATIO:.0f}x)."
                        )

            total_read = 0
            for info in infos:
                if info.is_dir():
                    continue
                member_read = 0
                crc = 0
                with zf.open(info, "r") as stream:
                    while True:
                        chunk = stream.read(65536)
                        if not chunk:
                            break
                        n_chunk = len(chunk)
                        member_read += n_chunk
                        total_read += n_chunk
                        if member_read > MAX_DOCTOR_ZIP_MEMBER_BYTES:
                            return (
                                f"Archive member `{info.filename}` exceeded safe streaming size limit "
                                f"({MAX_DOCTOR_ZIP_MEMBER_BYTES} bytes; possible Zip-Bomb)."
                            )
                        if total_read > MAX_DOCTOR_ZIP_TOTAL_BYTES:
                            return (
                                f"Archive exceeded cumulative safe decompression limit "
                                f"({MAX_DOCTOR_ZIP_TOTAL_BYTES} bytes; possible Zip-Bomb)."
                            )
                        if member_read > 256 * 1024 and info.compress_size > 0:
                            if (member_read / float(info.compress_size)) > MAX_DOCTOR_ZIP_COMPRESSION_RATIO:
                                return (
                                    f"Zip-Bomb suspected during streaming verification of member `{info.filename}`."
                                )
                        crc = zlib.crc32(chunk, crc)
                if (crc & 0xFFFFFFFF) != (info.CRC & 0xFFFFFFFF):
                    return f"Corrupt CRC inside archive (member `{info.filename}`)."
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError) as exc:
        return f"Corrupt, encrypted, or unreadable ZIP archive: {exc}"
    return None


@dataclass(frozen=True)
class StructuredErrorCode:
    """Immutable structured error record with plain-English cause and 1-step fix hint."""

    code: str
    title: str
    category: str
    severity: str
    cause: str
    fix_hint: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "code": self.code,
            "title": self.title,
            "category": self.category,
            "severity": self.severity,
            "cause": self.cause,
            "fix_hint": self.fix_hint,
        }


ERROR_CATALOG: Dict[str, StructuredErrorCode] = {
    "MW-E001": StructuredErrorCode(
        code="MW-E001",
        title="Project Directory Not Found or Inaccessible",
        category="storage",
        severity="ERROR",
        cause="The target project folder does not exist or cannot be read by the current user.",
        fix_hint="Verify the project folder path exists and grant read/write access to your user account.",
    ),
    "MW-E002": StructuredErrorCode(
        code="MW-E002",
        title="Stale or Active Project Lockfile Conflict",
        category="storage",
        severity="WARN",
        cause="A `.multiwriter.lock` file exists from another open session or an abruptly terminated process.",
        fix_hint="Close any other Multi-Writer window using this project, or run Multi-Writer Doctor Repair to reclaim a dead-PID lock.",
    ),
    "MW-E003": StructuredErrorCode(
        code="MW-E003",
        title="Unfinished Multi-File WAL Transaction Detected",
        category="recovery",
        severity="WARN",
        cause="An `.mw_journal.wal.json` transaction remained IN_PROGRESS after a crash or power loss.",
        fix_hint="Run `recover_project_wal(project_dir)` or click Repair in Multi-Writer Doctor to roll back cleanly.",
    ),
    "MW-E004": StructuredErrorCode(
        code="MW-E004",
        title="Orphaned Temporary Files Detected",
        category="recovery",
        severity="INFO",
        cause="One or more `.tmp.*` / `.*.tmp_*` staging files were left behind by an interrupted write.",
        fix_hint="Run Multi-Writer Doctor Repair (`sweep_orphaned_temp_files`) to delete orphaned temp files safely.",
    ),
    "MW-E005": StructuredErrorCode(
        code="MW-E005",
        title="Corrupt Project JSON Metadata",
        category="storage",
        severity="ERROR",
        cause="A project metadata file (`project.json`, `binder.json`, or `.recovery_journal.json`) contains invalid JSON.",
        fix_hint="Restore the latest verified `.mwbackup.zip` backup or inspect the quarantined `.corrupt.*.json` copy.",
    ),
    "MW-E006": StructuredErrorCode(
        code="MW-E006",
        title="Project Password Gate Locked or Rate-Limited",
        category="security",
        severity="ERROR",
        cause="The project is protected by `.mw_access.gate.json` and requires the correct password (or backoff cooldown elapsed).",
        fix_hint="Wait for any exponential backoff cooldown to expire and unlock with the valid project password.",
    ),
    "MW-E007": StructuredErrorCode(
        code="MW-E007",
        title="Encrypted Vault Authentication or Tamper Failure",
        category="security",
        severity="ERROR",
        cause="The `.mwvault` passphrase is incorrect or the vault header/tag/ciphertext has been modified or truncated.",
        fix_hint="Confirm the exact passphrase and restore an untampered copy of the `.mwvault` archive.",
    ),
    "MW-E008": StructuredErrorCode(
        code="MW-E008",
        title="Unsafe Archive Blocked (Zip-Slip, Zip-Bomb, or XXE)",
        category="security",
        severity="ERROR",
        cause="An incoming archive contained path traversal (`..`), symlinks, excessive uncompressed size, or XML `<!DOCTYPE`/`<!ENTITY`.",
        fix_hint="Do not import untrusted archives; re-export the document cleanly from a trusted editor.",
    ),
    "MW-E009": StructuredErrorCode(
        code="MW-E009",
        title="Unsupported, Encrypted, or Corrupted Input Format",
        category="io",
        severity="ERROR",
        cause="The file extension/magic bytes are unsupported, truncated, or password-encrypted (e.g. OLE2 EncryptedPackage).",
        fix_hint="Decrypt or re-save the file in a supported open format (`.md`, `.tex`, `.docx`, `.odt`, `.rtf`, `.csv`, `.ipynb`).",
    ),
    "MW-E010": StructuredErrorCode(
        code="MW-E010",
        title="Local LaTeX Compiler Not Found",
        category="toolchain",
        severity="WARN",
        cause="None of `pdflatex`, `xelatex`, `lualatex`, or `tectonic` were found on PATH.",
        fix_hint="Install TeX Live, MiKTeX, or Tectonic locally to enable offline LaTeX PDF compilation.",
    ),
    "MW-E011": StructuredErrorCode(
        code="MW-E011",
        title="LibreOffice (`soffice`) Not Found",
        category="toolchain",
        severity="WARN",
        cause="No `soffice` or `libreoffice` executable was detected for 1:1 Word/ODT print-layout rendering.",
        fix_hint="Install LibreOffice (open-source) to unlock 1:1 `.docx`/`.odt` PDF print preview.",
    ),
    "MW-E012": StructuredErrorCode(
        code="MW-E012",
        title="Ghostscript (`gs`) or `pdftoppm` Not Found",
        category="toolchain",
        severity="WARN",
        cause="Neither Ghostscript nor Poppler `pdftoppm` was found for local PDF page rasterization and PDF/A preflight.",
        fix_hint="Install `ghostscript` and/or `poppler-utils` via your OS package manager.",
    ),
    "MW-E013": StructuredErrorCode(
        code="MW-E013",
        title="Qt / PySide6 GUI Runtime Unavailable",
        category="runtime",
        severity="WARN",
        cause="PySide6 is not installed in the active Python environment, so Multi-Writer is running in headless mode.",
        fix_hint="Install the LGPLv3 GUI runtime via `pip install PySide6` to launch the desktop studio.",
    ),
    "MW-E014": StructuredErrorCode(
        code="MW-E014",
        title="Local Ollama Loopback Daemon Unreachable",
        category="ai",
        severity="INFO",
        cause="No local Ollama server responded on `127.0.0.1:11434` (offline writing features remain 100% functional).",
        fix_hint="Start Ollama locally (`ollama serve`) if you want optional offline AI drafting assistance.",
    ),
    "MW-E015": StructuredErrorCode(
        code="MW-E015",
        title="Low Disk Space or Read-Only Workspace Permissions",
        category="system",
        severity="ERROR",
        cause="Available free disk space is below 500 MiB or the target workspace cannot be written.",
        fix_hint="Free at least 500 MiB of disk space or move your project to a writable user Documents directory.",
    ),
    "MW-E016": StructuredErrorCode(
        code="MW-E016",
        title="Low Available System Memory (RAM)",
        category="system",
        severity="WARN",
        cause="Available system RAM is below 2 GiB, which may slow large LaTeX builds or local LLM inference.",
        fix_hint="Close unused memory-intensive apps or select a compact quantized local model (<= 4B parameters).",
    ),
    "MW-E017": StructuredErrorCode(
        code="MW-E017",
        title="SQLite Engine or Integrity Check Failure",
        category="runtime",
        severity="ERROR",
        cause="Python's `sqlite3` runtime failed its self-test or a workspace SQLite database failed `PRAGMA integrity_check`.",
        fix_hint="Verify your Python `sqlite3` installation and restore any damaged `.sqlite` database from backup.",
    ),
    "MW-E018": StructuredErrorCode(
        code="MW-E018",
        title="Privacy, PHI, or Secret Pre-Flight Blocker",
        category="privacy",
        severity="ERROR",
        cause="Sensitive personal identifiers, clinical sample IDs, personal paths, credit cards, seed phrases, or API keys were found.",
        fix_hint="Redact or remove every flagged secret/identifier shown in Privacy Pre-Flight before exporting or sharing.",
    ),
    "MW-E019": StructuredErrorCode(
        code="MW-E019",
        title="Deceptive Phishing or Dangerous Link Detected",
        category="security",
        severity="ERROR",
        cause="A document link uses mismatched visible domains, Punycode/homographs, `@` credential stuffing, IP literals, or dangerous schemes.",
        fix_hint="Inspect and replace every flagged link with a verified plain HTTPS destination URL.",
    ),
    "MW-E020": StructuredErrorCode(
        code="MW-E020",
        title="Untrusted or SHA-256 Tampered Local Plugin Blocked",
        category="security",
        severity="ERROR",
        cause="A local plugin is not in `trusted_plugins.json` or its `plugin.json`/`.py` bundle hash changed after approval.",
        fix_hint="Review the plugin source code carefully and explicitly re-approve its SHA-256 hash in Plugin Manager.",
    ),
}


def get_error_info(code: str) -> StructuredErrorCode:
    """Look up a structured `MW-E001`..`MW-E020` error code record."""
    norm = str(code or "").strip().upper()
    if norm not in ERROR_CATALOG:
        raise KeyError(f"Unknown Multi-Writer structured error code: {code!r}")
    return ERROR_CATALOG[norm]


def format_error(code: str, detail: str = "") -> str:
    """Format a user-facing plain-English error summary with exact 1-step fix hint."""
    info = get_error_info(code)
    suffix = f" Details: {detail}" if detail else ""
    return f"[{info.code}] {info.title}: {info.cause}{suffix} Fix: {info.fix_hint}"


def _is_pid_alive_safe(pid: int) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception as exc:
            log_suppressed(_logger, f"Windows PID probe failed for {pid}", exc)
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        log_suppressed(_logger, f"POSIX PID probe failed for {pid}", exc)
        return True


def _detect_ram_mib() -> Dict[str, Optional[float]]:
    """Best-effort stdlib-only detection of total and available system RAM in MiB."""
    total_mib: Optional[float] = None
    avail_mib: Optional[float] = None
    if os.path.isfile("/proc/meminfo"):
        try:
            with open("/proc/meminfo", "r", encoding="ascii", errors="ignore") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            total_mib = round(int(parts[1]) / 1024.0, 1)
                    elif line.startswith("MemAvailable:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            avail_mib = round(int(parts[1]) / 1024.0, 1)
        except OSError as exc:
            log_suppressed(_logger, "Could not read /proc/meminfo for RAM telemetry", exc)
    elif os.name == "nt":
        try:
            import ctypes

            class _MemStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat_obj = _MemStatusEx()
            stat_obj.dwLength = ctypes.sizeof(_MemStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat_obj)):
                total_mib = round(stat_obj.ullTotalPhys / (1024.0 * 1024.0), 1)
                avail_mib = round(stat_obj.ullAvailPhys / (1024.0 * 1024.0), 1)
        except Exception as exc:
            log_suppressed(_logger, "Windows GlobalMemoryStatusEx failed", exc)
    elif hasattr(os, "sysconf"):
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if isinstance(pages, int) and isinstance(page_size, int) and pages > 0:
                total_mib = round((pages * page_size) / (1024.0 * 1024.0), 1)
        except (ValueError, OSError) as exc:
            log_suppressed(_logger, "POSIX sysconf RAM probe failed", exc)
    return {"total_mib": total_mib, "available_mib": avail_mib}


def _scrub_string_privacy(text: str) -> str:
    """Redact personal paths, usernames, emails, secrets, and IDs from diagnostic strings."""
    if not text:
        return ""
    s = str(text)
    # 1. Redact full multi-line PEM private key blocks first
    s = re.sub(
        r"-----BEGIN(?: [A-Z0-9]+)* PRIVATE KEY-----[\s\S]*?-----END(?: [A-Z0-9]+)* PRIVATE KEY-----",
        "-----BEGIN [REDACTED] PRIVATE KEY-----",
        s,
    )
    # 2. Redact personal filesystem paths (POSIX, macOS, Windows, UNC)
    s = PrivacyPreflightScanner._PERSONAL_PATH_RE.sub(
        lambda m: PrivacyPreflightScanner.redact_match(m.group(0), "personal_path"),
        s,
    )
    # 3. Redact clinical IDs
    s = PrivacyPreflightScanner._CLINICAL_ID_RE.sub(
        lambda m: PrivacyPreflightScanner.redact_match(m.group(1), "clinical_id"),
        s,
    )
    # 4. Redact secrets & tokens
    for _subcat, pat, _msg in PrivacyPreflightScanner._SECRET_PATTERNS:
        s = pat.sub(
            lambda m: PrivacyPreflightScanner.redact_match(m.group(0), "secret_key"),
            s,
        )
    # 5. Redact Luhn-valid SA IDs
    def _scrub_sa(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(1))
        if PrivacyPreflightScanner.is_valid_sa_id(digits):
            return PrivacyPreflightScanner.redact_match(digits, "sa_id_number")
        return m.group(0)
    s = PrivacyPreflightScanner._SA_ID_RE.sub(_scrub_sa, s)

    # 6. Redact Luhn-valid credit cards
    def _scrub_cc(m: re.Match) -> str:
        if PrivacyPreflightScanner._is_valid_credit_card(m.group(0)):
            return PrivacyPreflightScanner.redact_match(m.group(0), "credit_card")
        return m.group(0)
    s = PrivacyPreflightScanner._CREDIT_CARD_RE.sub(_scrub_cc, s)

    # 7. Redact emails and phone numbers
    if "@" in s:
        s = PrivacyPreflightScanner._EMAIL_RE.sub(
            lambda m: PrivacyPreflightScanner.redact_match(m.group(0), "personal_email"),
            s,
        )
    s = PrivacyPreflightScanner._PHONE_RE.sub(
        lambda m: PrivacyPreflightScanner.redact_match(m.group(0), "personal_phone"),
        s,
    )
    return s


def _scrub_recursive(obj: Any) -> Any:
    if isinstance(obj, str):
        return _scrub_string_privacy(obj)
    if isinstance(obj, dict):
        return {_scrub_string_privacy(str(k)): _scrub_recursive(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_scrub_recursive(item) for item in obj]
    return obj


class MultiWriterDoctor:
    """
    100% offline environment diagnostics, workspace inspector, safe auto-repairer,
    and privacy-redacted support-bundle exporter.
    """

    def __init__(self, *, ollama_port: int = 11434, ollama_timeout: float = 0.25) -> None:
        self.ollama_host: str = "127.0.0.1"
        self.ollama_port: int = int(ollama_port)
        self.ollama_timeout: float = max(0.05, min(2.0, float(ollama_timeout)))

    def _probe_ollama_loopback(self) -> Dict[str, Any]:
        """Strictly loopback TCP connect probe to 127.0.0.1:<port> (never touches external networks)."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.ollama_timeout)
        try:
            rc = sock.connect_ex((self.ollama_host, self.ollama_port))
            reachable = (rc == 0)
        except OSError as exc:
            log_suppressed(_logger, "Ollama loopback probe error", exc)
            reachable = False
        finally:
            try:
                sock.close()
            except OSError as exc:
                log_suppressed(_logger, "Error closing Ollama loopback probe socket", exc)

        if reachable:
            return {
                "name": "ollama_loopback",
                "status": "OK",
                "summary": f"Local Ollama daemon reachable at {self.ollama_host}:{self.ollama_port}.",
                "error_code": None,
                "fix_hint": "",
                "details": {"host": self.ollama_host, "port": self.ollama_port, "reachable": True},
            }
        err = ERROR_CATALOG["MW-E014"]
        return {
            "name": "ollama_loopback",
            "status": "INFO",
            "summary": f"Ollama not running on {self.ollama_host}:{self.ollama_port} (optional offline AI).",
            "error_code": err.code,
            "fix_hint": err.fix_hint,
            "details": {"host": self.ollama_host, "port": self.ollama_port, "reachable": False},
        }

    def run_environment_checks(
        self,
        *,
        project_dir: Optional[str] = None,
        check_ollama: bool = True,
    ) -> Dict[str, Any]:
        """Run all 10 offline system & toolchain readiness checks cleanly."""
        checks: List[Dict[str, Any]] = []

        # 1. Python runtime
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        py_ok = sys.version_info >= (3, 9)
        checks.append({
            "name": "python",
            "status": "OK" if py_ok else "WARN",
            "summary": f"Python {py_ver} ({platform.system()} {platform.machine()})",
            "error_code": None,
            "fix_hint": "" if py_ok else "Upgrade to Python 3.9 or newer.",
            "details": {
                "version": py_ver,
                "platform": platform.system(),
                "machine": platform.machine(),
            },
        })

        # 2. Qt / PySide6 runtime
        qt_available = False
        qt_ver = ""
        try:
            import PySide6  # type: ignore[import-not-found]
            qt_available = True
            qt_ver = str(getattr(PySide6, "__version__", "installed"))
        except ImportError:
            qt_available = False
        if qt_available:
            checks.append({
                "name": "qt",
                "status": "OK",
                "summary": f"PySide6 {qt_ver} available (QPA={os.environ.get('QT_QPA_PLATFORM', 'default')}).",
                "error_code": None,
                "fix_hint": "",
                "details": {"available": True, "version": qt_ver},
            })
        else:
            err = ERROR_CATALOG["MW-E013"]
            checks.append({
                "name": "qt",
                "status": "WARN",
                "summary": "PySide6 GUI runtime not installed (headless mode active).",
                "error_code": err.code,
                "fix_hint": err.fix_hint,
                "details": {"available": False, "version": ""},
            })

        # 3. TeX toolchain
        tex_bins = {b: bool(shutil.which(b)) for b in ("pdflatex", "xelatex", "lualatex", "tectonic", "bibtex", "biber")}
        found_tex = [k for k, v in tex_bins.items() if v]
        if any(tex_bins[k] for k in ("pdflatex", "xelatex", "lualatex", "tectonic")):
            checks.append({
                "name": "tex",
                "status": "OK",
                "summary": f"Local TeX engines found: {', '.join(found_tex)}.",
                "error_code": None,
                "fix_hint": "",
                "details": tex_bins,
            })
        else:
            err = ERROR_CATALOG["MW-E010"]
            checks.append({
                "name": "tex",
                "status": "WARN",
                "summary": "No local TeX compiler detected on PATH.",
                "error_code": err.code,
                "fix_hint": err.fix_hint,
                "details": tex_bins,
            })

        # 4. LibreOffice
        lo_found = bool(shutil.which("soffice") or shutil.which("libreoffice"))
        if lo_found:
            checks.append({
                "name": "libreoffice",
                "status": "OK",
                "summary": "LibreOffice (`soffice`) available for 1:1 Office conversion.",
                "error_code": None,
                "fix_hint": "",
                "details": {"available": True},
            })
        else:
            err = ERROR_CATALOG["MW-E011"]
            checks.append({
                "name": "libreoffice",
                "status": "WARN",
                "summary": "LibreOffice (`soffice`) not detected on PATH.",
                "error_code": err.code,
                "fix_hint": err.fix_hint,
                "details": {"available": False},
            })

        # 5. Ghostscript / Poppler pdftoppm
        gs_found = bool(shutil.which("gs") or shutil.which("gswin64c"))
        ppm_found = bool(shutil.which("pdftoppm"))
        if gs_found or ppm_found:
            checks.append({
                "name": "ghostscript",
                "status": "OK",
                "summary": f"PDF raster tools available (gs={gs_found}, pdftoppm={ppm_found}).",
                "error_code": None,
                "fix_hint": "",
                "details": {"gs": gs_found, "pdftoppm": ppm_found},
            })
        else:
            err = ERROR_CATALOG["MW-E012"]
            checks.append({
                "name": "ghostscript",
                "status": "WARN",
                "summary": "Neither Ghostscript (`gs`) nor `pdftoppm` found on PATH.",
                "error_code": err.code,
                "fix_hint": err.fix_hint,
                "details": {"gs": False, "pdftoppm": False},
            })

        # 6. SQLite self-check
        try:
            conn = sqlite3.connect(":memory:")
            try:
                row = conn.execute("PRAGMA integrity_check").fetchone()
                ok_sql = bool(row and str(row[0]).lower() == "ok")
            finally:
                conn.close()
            if ok_sql:
                checks.append({
                    "name": "sqlite",
                    "status": "OK",
                    "summary": f"SQLite {sqlite3.sqlite_version} passed integrity self-test.",
                    "error_code": None,
                    "fix_hint": "",
                    "details": {"version": sqlite3.sqlite_version, "integrity": "ok"},
                })
            else:
                raise sqlite3.DatabaseError("PRAGMA integrity_check returned non-ok")
        except Exception as exc:
            err = ERROR_CATALOG["MW-E017"]
            log_suppressed(_logger, "SQLite doctor check failed", exc)
            checks.append({
                "name": "sqlite",
                "status": "FAIL",
                "summary": f"SQLite self-test failed: {exc}",
                "error_code": err.code,
                "fix_hint": err.fix_hint,
                "details": {"version": sqlite3.sqlite_version, "integrity": "failed"},
            })

        # 7. Ollama loopback
        if check_ollama:
            checks.append(self._probe_ollama_loopback())
        else:
            checks.append({
                "name": "ollama_loopback",
                "status": "INFO",
                "summary": "Ollama loopback check skipped by caller.",
                "error_code": None,
                "fix_hint": "",
                "details": {"skipped": True},
            })

        # 8. System RAM
        ram = _detect_ram_mib()
        avail_mib = ram.get("available_mib")
        total_mib = ram.get("total_mib")
        if avail_mib is not None and avail_mib < 2048.0:
            err = ERROR_CATALOG["MW-E016"]
            checks.append({
                "name": "ram",
                "status": "WARN",
                "summary": f"Low available RAM: {avail_mib:.0f} MiB free / {total_mib or 0:.0f} MiB total.",
                "error_code": err.code,
                "fix_hint": err.fix_hint,
                "details": ram,
            })
        else:
            checks.append({
                "name": "ram",
                "status": "OK",
                "summary": (
                    f"System RAM: {avail_mib:.0f} MiB available / {total_mib:.0f} MiB total."
                    if (avail_mib is not None and total_mib is not None)
                    else f"System RAM total: {total_mib:.0f} MiB." if total_mib is not None else "RAM telemetry unavailable."
                ),
                "error_code": None,
                "fix_hint": "",
                "details": ram,
            })

        # 9. Disk space
        disk_target = project_dir if (project_dir and os.path.exists(project_dir)) else tempfile.gettempdir()
        try:
            du = shutil.disk_usage(disk_target)
            free_mib = round(du.free / (1024.0 * 1024.0), 1)
            total_disk_mib = round(du.total / (1024.0 * 1024.0), 1)
            if free_mib < 500.0:
                err = ERROR_CATALOG["MW-E015"]
                checks.append({
                    "name": "disk",
                    "status": "FAIL",
                    "summary": f"Critically low disk space: {free_mib:.1f} MiB free.",
                    "error_code": err.code,
                    "fix_hint": err.fix_hint,
                    "details": {"free_mib": free_mib, "total_mib": total_disk_mib},
                })
            else:
                checks.append({
                    "name": "disk",
                    "status": "OK",
                    "summary": f"Disk free space healthy: {free_mib:,.1f} MiB available.",
                    "error_code": None,
                    "fix_hint": "",
                    "details": {"free_mib": free_mib, "total_mib": total_disk_mib},
                })
        except OSError as exc:
            err = ERROR_CATALOG["MW-E015"]
            log_suppressed(_logger, "Disk usage probe failed", exc)
            checks.append({
                "name": "disk",
                "status": "FAIL",
                "summary": f"Could not inspect disk space: {exc}",
                "error_code": err.code,
                "fix_hint": err.fix_hint,
                "details": {},
            })

        # 10. Workspace write permissions
        perm_target = project_dir if project_dir else tempfile.gettempdir()
        perm_ok = False
        probe_path: Optional[str] = None
        try:
            if os.path.isdir(perm_target):
                with tempfile.NamedTemporaryFile(
                    mode="wb", dir=perm_target, prefix=".mw_doc_probe_", suffix=".tmp", delete=False
                ) as fh:
                    probe_path = fh.name
                    fh.write(b"ok")
                    fh.flush()
                os.unlink(probe_path)
                probe_path = None
                perm_ok = True
        except OSError as exc:
            log_suppressed(_logger, "Doctor write permission probe failed", exc)
            if probe_path and os.path.exists(probe_path):
                try:
                    os.unlink(probe_path)
                except OSError as rm_exc:
                    log_suppressed(_logger, "Failed removing doctor permission probe file", rm_exc)
        if perm_ok:
            checks.append({
                "name": "permissions",
                "status": "OK",
                "summary": "Workspace directory is readable and writable.",
                "error_code": None,
                "fix_hint": "",
                "details": {"writable": True},
            })
        else:
            err = ERROR_CATALOG["MW-E015"] if os.path.exists(perm_target) else ERROR_CATALOG["MW-E001"]
            checks.append({
                "name": "permissions",
                "status": "FAIL",
                "summary": "Workspace directory is missing or not writable.",
                "error_code": err.code,
                "fix_hint": err.fix_hint,
                "details": {"writable": False},
            })

        fail_count = sum(1 for c in checks if c["status"] == "FAIL")
        warn_count = sum(1 for c in checks if c["status"] == "WARN")
        overall = "FAIL" if fail_count > 0 else ("WARN" if warn_count > 0 else "HEALTHY")
        return {
            "overall_status": overall,
            "checked_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "fail_count": fail_count,
            "warn_count": warn_count,
            "checks": checks,
        }

    def inspect_project(self, project_dir: str) -> Dict[str, Any]:
        """
        Strictly read-only inspection of a project directory for stale lockfiles,
        orphaned `.tmp.*` files, unfinished WAL transactions, corrupt JSON metadata,
        and corrupt `.zip`/`.mwbackup.zip` archives.
        """
        real_root = os.path.realpath(project_dir)
        issues: List[Dict[str, Any]] = []
        if not os.path.isdir(real_root):
            err = ERROR_CATALOG["MW-E001"]
            issues.append({
                "code": err.code,
                "severity": err.severity,
                "path_rel": ".",
                "description": f"Project directory does not exist.",
                "fix_hint": err.fix_hint,
                "repairable": False,
            })
            return {"status": "ERROR", "issue_count": len(issues), "issues": issues}

        my_host = socket.gethostname()

        # 1. Advisory lockfile check
        lock_file = os.path.join(real_root, ".multiwriter.lock")
        if os.path.isfile(lock_file):
            stale = False
            corrupt = False
            desc = "Active `.multiwriter.lock` detected."
            try:
                with open(lock_file, "r", encoding="utf-8-sig") as fh:
                    lock_data = json.load(fh)
                if not isinstance(lock_data, dict):
                    corrupt = True
                    desc = "Corrupt `.multiwriter.lock` (non-object JSON)."
                else:
                    pid = lock_data.get("pid")
                    host = str(lock_data.get("hostname") or "")
                    if isinstance(pid, int) and host == my_host and not _is_pid_alive_safe(pid):
                        stale = True
                        desc = f"Stale `.multiwriter.lock` from dead local PID {pid}."
            except Exception:
                corrupt = True
                desc = "Corrupt or unreadable `.multiwriter.lock` JSON."
            err = ERROR_CATALOG["MW-E002"]
            issues.append({
                "code": err.code,
                "severity": "WARN",
                "path_rel": ".multiwriter.lock",
                "description": desc,
                "fix_hint": err.fix_hint,
                "repairable": bool(stale or corrupt),
                "stale_lock": stale,
                "corrupt_lock": corrupt,
            })

        # 2. Unfinished WAL transaction check
        wal_path = os.path.join(real_root, WAL_JOURNAL_FILENAME)
        if os.path.isfile(wal_path):
            err = ERROR_CATALOG["MW-E003"]
            wal_status = "UNKNOWN"
            try:
                with open(wal_path, "r", encoding="utf-8-sig") as fh:
                    wdata = json.load(fh)
                if isinstance(wdata, dict):
                    wal_status = str(wdata.get("status") or "UNKNOWN")
            except Exception:
                wal_status = "CORRUPT"
            issues.append({
                "code": err.code,
                "severity": "WARN",
                "path_rel": WAL_JOURNAL_FILENAME,
                "description": f"Unfinished WAL transaction journal detected (status={wal_status}).",
                "fix_hint": err.fix_hint,
                "repairable": True,
            })

        # 3. Orphaned temp files check (read-only walk)
        for dirpath, dirnames, filenames in os.walk(real_root, followlinks=False):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in (".git", "__pycache__", ".mw_wal_backups", ".mw_quarantine")
                and not os.path.islink(os.path.join(dirpath, d))
            )
            for fname in sorted(filenames):
                full_p = os.path.join(dirpath, fname)
                if os.path.islink(full_p):
                    continue
                rel = os.path.relpath(full_p, real_root).replace("\\", "/")
                if _is_orphaned_temp_filename(fname):
                    err = ERROR_CATALOG["MW-E004"]
                    issues.append({
                        "code": err.code,
                        "severity": "INFO",
                        "path_rel": rel,
                        "description": f"Orphaned temporary file `{rel}` left from an interrupted write.",
                        "fix_hint": err.fix_hint,
                        "repairable": True,
                    })
                elif fname.lower().endswith((".mwbackup.zip", ".zip")):
                    if not zipfile.is_zipfile(full_p):
                        err = ERROR_CATALOG["MW-E009"]
                        issues.append({
                            "code": err.code,
                            "severity": "WARN",
                            "path_rel": rel,
                            "description": f"Corrupt ZIP/backup archive `{rel}` (invalid zip structure).",
                            "fix_hint": "Run Doctor Repair to quarantine the corrupt archive safely.",
                            "repairable": True,
                            "corrupt_archive": True,
                        })
                    else:
                        try:
                            zip_issue = _verify_zip_archive_bounded(full_p)
                            if zip_issue is not None:
                                err = ERROR_CATALOG["MW-E009"]
                                issues.append({
                                    "code": err.code,
                                    "severity": "WARN",
                                    "path_rel": rel,
                                    "description": f"Unsafe or corrupt archive `{rel}`: {zip_issue}",
                                    "fix_hint": "Run Doctor Repair to quarantine the corrupt archive safely.",
                                    "repairable": True,
                                    "corrupt_archive": True,
                                })
                        except Exception as exc:
                            log_suppressed(_logger, f"Unreadable or corrupt archive {rel!r}", exc)
                            err = ERROR_CATALOG["MW-E009"]
                            issues.append({
                                "code": err.code,
                                "severity": "WARN",
                                "path_rel": rel,
                                "description": f"Unreadable archive `{rel}`.",
                                "fix_hint": "Run Doctor Repair to quarantine the corrupt archive safely.",
                                "repairable": True,
                                "corrupt_archive": True,
                            })

        # 4. Core JSON metadata validation
        for meta_name in ("project.json", "binder.json", ".recovery_journal.json"):
            mp = os.path.join(real_root, meta_name)
            if os.path.isfile(mp):
                try:
                    with open(mp, "r", encoding="utf-8-sig") as fh:
                        parsed = json.load(fh)
                    if not isinstance(parsed, dict):
                        raise ValueError("root must be a JSON object")
                except Exception as exc:
                    err = ERROR_CATALOG["MW-E005"]
                    issues.append({
                        "code": err.code,
                        "severity": "ERROR",
                        "path_rel": meta_name,
                        "description": f"Malformed JSON in `{meta_name}`: {exc}",
                        "fix_hint": err.fix_hint,
                        "repairable": False,
                    })

        # 5. Password gate status (informational)
        gate_status = ProjectPasswordGate.get_gate_status(real_root)
        status = (
            "ERROR" if any(i["severity"] == "ERROR" for i in issues)
            else ("NEEDS_REPAIR" if issues else "HEALTHY")
        )
        return {
            "status": status,
            "issue_count": len(issues),
            "repairable_count": sum(1 for i in issues if i.get("repairable")),
            "password_gate": gate_status,
            "issues": issues,
        }

    def repair_project(self, project_dir: str, *, dry_run: bool = False) -> Dict[str, Any]:
        """
        Safely repair stale dead-PID lockfiles, unfinished WAL transactions,
        orphaned `.tmp.*` files, and corrupt archives (quarantined, NEVER deleted).
        Never removes active live-PID lockfiles or user manuscripts.
        """
        real_root = os.path.realpath(project_dir)
        inspection = self.inspect_project(real_root)
        actions: List[str] = []
        removed_stale_locks: List[str] = []
        quarantined_archives: List[str] = []
        wal_recovery: Dict[str, Any] = {"recovered": False, "action": "clean"}
        swept_temps: List[str] = []

        if not os.path.isdir(real_root):
            return {
                "ok": False,
                "dry_run": bool(dry_run),
                "actions_taken": [],
                "removed_stale_locks": [],
                "wal_recovery": wal_recovery,
                "swept_temp_files": [],
                "quarantined_archives": [],
                "remaining_issues": inspection["issues"],
            }

        # 1. Stale or corrupt lockfile removal (NEVER touches live-PID locks!)
        for issue in inspection["issues"]:
            if issue.get("code") == "MW-E002" and issue.get("repairable"):
                lock_path = os.path.join(real_root, ".multiwriter.lock")
                if dry_run:
                    actions.append("Would remove stale/corrupt `.multiwriter.lock`.")
                else:
                    try:
                        if os.path.exists(lock_path):
                            os.unlink(lock_path)
                            _fsync_directory(real_root)
                            removed_stale_locks.append(".multiwriter.lock")
                            actions.append("Removed stale/corrupt `.multiwriter.lock`.")
                    except OSError as exc:
                        log_suppressed(_logger, "Failed removing stale lockfile", exc)

        # 2. WAL rollback & orphaned temp sweep
        wal_path = os.path.join(real_root, WAL_JOURNAL_FILENAME)
        if os.path.isfile(wal_path):
            if dry_run:
                actions.append(f"Would recover unfinished WAL transaction `{WAL_JOURNAL_FILENAME}`.")
            else:
                wal_recovery = recover_project_wal(real_root)
                swept_temps = list(wal_recovery.get("swept_temp_files", []))
                actions.append(f"WAL recovery completed (action={wal_recovery.get('action')}).")
        else:
            temp_issues = [i["path_rel"] for i in inspection["issues"] if i.get("code") == "MW-E004"]
            if temp_issues:
                if dry_run:
                    actions.append(f"Would sweep {len(temp_issues)} orphaned temporary file(s).")
                else:
                    swept_temps = sweep_orphaned_temp_files(real_root)
                    if swept_temps:
                        actions.append(f"Swept {len(swept_temps)} orphaned temporary file(s).")

        # 3. Quarantine corrupt archives safely (move into .mw_quarantine/, never delete)
        for issue in inspection["issues"]:
            if issue.get("corrupt_archive"):
                rel = issue["path_rel"]
                abs_src = os.path.realpath(os.path.join(real_root, rel))
                if os.path.commonpath([real_root, abs_src]) != real_root:
                    continue
                if dry_run:
                    actions.append(f"Would quarantine corrupt archive `{rel}` to `.mw_quarantine/`.")
                else:
                    q_dir = os.path.join(real_root, ".mw_quarantine")
                    os.makedirs(q_dir, exist_ok=True)
                    ts = int(time.time() * 1000)
                    q_name = f"{os.path.basename(abs_src)}.corrupt.{ts}"
                    q_dst = os.path.join(q_dir, q_name)
                    try:
                        os.replace(abs_src, q_dst)
                        _fsync_directory(q_dir)
                        _fsync_directory(os.path.dirname(abs_src))
                        quarantined_archives.append(rel)
                        actions.append(f"Quarantined corrupt archive `{rel}` -> `.mw_quarantine/{q_name}`.")
                    except OSError as exc:
                        log_suppressed(_logger, f"Could not quarantine corrupt archive {rel!r}", exc)

        post = inspection if dry_run else self.inspect_project(real_root)
        return {
            "ok": True,
            "dry_run": bool(dry_run),
            "actions_taken": actions,
            "removed_stale_locks": removed_stale_locks,
            "wal_recovery": wal_recovery,
            "swept_temp_files": swept_temps,
            "quarantined_archives": quarantined_archives,
            "remaining_issues": post["issues"],
        }

    def export_diagnostics_bundle(
        self,
        output_path: str,
        *,
        project_dir: Optional[str] = None,
        bundle_format: Optional[str] = None,
        check_ollama: bool = False,
        extra_notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Export a 100% privacy-redacted diagnostics JSON or ZIP bundle.

        Scrubs every string recursively (personal paths, clinical IDs, SA IDs,
        credit cards, seed phrases, secrets, emails, phones) and asserts zero
        `PrivacyPreflightScanner` blockers before writing atomically with `0o600`.
        """
        abs_out = os.path.abspath(output_path)
        fmt = (bundle_format or ("json" if abs_out.lower().endswith(".json") else "zip")).strip().lower()
        if fmt not in ("json", "zip"):
            raise ValueError(f"Unsupported diagnostics bundle format {fmt!r}; expected 'json' or 'zip'.")

        env_report = self.run_environment_checks(project_dir=project_dir, check_ollama=check_ollama)
        proj_report = self.inspect_project(project_dir) if project_dir else None

        raw_payload: Dict[str, Any] = {
            "schema_version": 1,
            "tool": "MultiWriterDoctor",
            "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "privacy_redacted": True,
            "environment": env_report,
            "project_inspection": proj_report,
            "error_catalog_count": len(ERROR_CATALOG),
            "notes": str(extra_notes or ""),
        }
        redacted_payload = _scrub_recursive(raw_payload)
        json_text = json.dumps(redacted_payload, indent=2, sort_keys=True, allow_nan=False) + "\n"

        # Verify zero privacy/secret blockers survive redaction (fail closed!)
        scanner = PrivacyPreflightScanner()
        verify_scan = scanner.scan_text(json_text, source="doctor_diagnostics.json")
        if verify_scan["blocked_count"] > 0:
            raise ValueError(
                f"Diagnostics bundle failed privacy gate ({verify_scan['blocked_count']} blocked findings)."
            )

        os.makedirs(os.path.dirname(abs_out), exist_ok=True)
        if fmt == "json":
            atomic_write_bytes(abs_out, json_text.encode("utf-8"), mode=0o600)
        else:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("diagnostics/doctor_report.json", json_text.encode("utf-8"))
                catalog_json = json.dumps(
                    {k: v.to_dict() for k, v in sorted(ERROR_CATALOG.items())},
                    indent=2,
                    sort_keys=True,
                ) + "\n"
                zf.writestr("diagnostics/error_catalog.json", catalog_json.encode("utf-8"))
            atomic_write_bytes(abs_out, buf.getvalue(), mode=0o600)

        return {
            "ok": True,
            "format": fmt,
            "output_path": abs_out,
            "privacy_status": verify_scan["status"],
            "blocked_count": verify_scan["blocked_count"],
            "overall_status": env_report["overall_status"],
        }

    def build_optional_runtime_guide(
        self,
        *,
        system_name: Optional[str] = None,
        which_fn: Optional[Callable[[str], Optional[str]]] = None,
    ) -> Dict[str, Any]:
        """Inspect optional external runtimes and return zero-sudo install guidance for missing ones."""
        return build_optional_runtime_guide(system_name=system_name, which_fn=which_fn)

    def check_rootless_unprivileged(
        self,
        *,
        raise_on_privileged: bool = False,
    ) -> Dict[str, Any]:
        """Verify Multi-Writer is running strictly unprivileged (no root/sudo/Administrator)."""
        return enforce_rootless_unprivileged(raise_on_privileged=raise_on_privileged)


# ==============================================================================
# 2b. Strict Rootless / Zero-Special-Access Runtime Guard
# ==============================================================================


class PrivilegedExecutionError(PermissionError):
    """Raised when Multi-Writer is executed with elevated root/sudo/Administrator privileges."""


def _is_windows_admin_default() -> bool:
    """Safely probe Windows Administrator token without requiring pywin32."""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception as exc:
        log_suppressed(_logger, "Windows IsUserAnAdmin probe failed", exc)
        return False


def enforce_rootless_unprivileged(
    *,
    raise_on_privileged: bool = False,
    env: Optional[Dict[str, str]] = None,
    platform_name: Optional[str] = None,
    geteuid_fn: Optional[Callable[[], int]] = None,
    getuid_fn: Optional[Callable[[], int]] = None,
    is_windows_admin_fn: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """
    Verify Multi-Writer is running strictly in unprivileged user-space (zero special access):
      - Unix (Linux / macOS): rejects effective UID 0 (`os.geteuid() == 0`), real UID 0
        (`os.getuid() == 0`), or elevation markers (`SUDO_UID`, `SUDO_USER`, `SUDO_COMMAND`,
        `DOAS_USER`, `PKEXEC_UID`).
      - Windows: rejects Administrator tokens (`ctypes.windll.shell32.IsUserAnAdmin()`).
    """
    os_key = _normalize_guide_os(platform_name)
    environ = env if env is not None else os.environ
    reasons: List[str] = []

    if os_key in ("linux", "darwin"):
        euid_probe = geteuid_fn if callable(geteuid_fn) else getattr(os, "geteuid", None)
        if callable(euid_probe):
            try:
                if int(euid_probe()) == 0:
                    reasons.append("Process is running as root (effective UID == 0).")
            except Exception as exc:
                log_suppressed(_logger, "geteuid() probe failed", exc)
        uid_probe = getuid_fn if callable(getuid_fn) else getattr(os, "getuid", None)
        if callable(uid_probe):
            try:
                if int(uid_probe()) == 0:
                    reasons.append("Process is running as root (real UID == 0).")
            except Exception as exc:
                log_suppressed(_logger, "getuid() probe failed", exc)
        for marker in ("SUDO_UID", "SUDO_USER", "SUDO_COMMAND", "DOAS_USER", "PKEXEC_UID"):
            val = str(environ.get(marker, "") or "").strip()
            if val:
                reasons.append(f"Elevated privilege marker '{marker}' is active in environment.")
    elif os_key == "windows":
        admin_probe = is_windows_admin_fn if callable(is_windows_admin_fn) else _is_windows_admin_default
        try:
            if bool(admin_probe()):
                reasons.append("Process is running with Windows Administrator privileges (IsUserAnAdmin() == True).")
        except Exception as exc:
            log_suppressed(_logger, "Windows admin elevation probe failed", exc)

    is_privileged = len(reasons) > 0
    remediation = (
        "Re-run Multi-Writer as a standard unprivileged user account without elevated privileges."
        if is_privileged
        else "Verified strict rootless unprivileged user-space execution."
    )
    if is_privileged and raise_on_privileged:
        raise PrivilegedExecutionError(f"Rootless execution policy violation: {' '.join(reasons)} {remediation}")

    return {
        "rootless": not is_privileged,
        "privileged": is_privileged,
        "os": os_key,
        "reasons": reasons,
        "remediation": remediation,
    }


# ==============================================================================
# 3. Optional Runtime Zero-Sudo User-Space Setup Guide (`HealthBeacon --guide`)
# ==============================================================================

OPTIONAL_RUNTIMES: Tuple[str, ...] = ("pdflatex", "biber", "python3", "Rscript", "ollama")

_OPTIONAL_RUNTIME_METADATA: Dict[str, Dict[str, Any]] = {
    "pdflatex": {
        "purpose": "Offline LaTeX (.tex) PDF compilation in TeXAtelier.",
        "install_dir": {
            "linux": "~/.TinyTeX/bin",
            "darwin": "~/Library/TinyTeX/bin",
            "windows": "%APPDATA%\\TinyTeX\\bin\\windows",
        },
        "commands": {
            "linux": [
                "curl -fsSL https://yihui.org/tinytex/install-bin-unix.sh | sh",
                "export PATH=\"$HOME/.TinyTeX/bin/x86_64-linux:$PATH\"",
            ],
            "darwin": [
                "curl -fsSL https://yihui.org/tinytex/install-bin-unix.sh | sh",
                "export PATH=\"$HOME/Library/TinyTeX/bin/universal-darwin:$PATH\"",
            ],
            "windows": [
                "winget install --scope user --id MiKTeX.MiKTeX",
                "# Or install TinyTeX user-space into %APPDATA%\\TinyTeX (zero Administrator rights)",
            ],
        },
        "verify_command": "pdflatex --version",
    },
    "biber": {
        "purpose": "BibLaTeX bibliography & citation sorting engine paired with TeXAtelier.",
        "install_dir": {
            "linux": "~/.TinyTeX/bin",
            "darwin": "~/Library/TinyTeX/bin",
            "windows": "%APPDATA%\\TinyTeX\\bin\\windows",
        },
        "commands": {
            "linux": [
                "tlmgr install biber biblatex",
                "# Runs strictly inside user-space ~/.TinyTeX (zero root/admin privileges)",
            ],
            "darwin": [
                "tlmgr install biber biblatex",
                "# Runs strictly inside user-space ~/Library/TinyTeX (zero root/admin privileges)",
            ],
            "windows": [
                "tlmgr install biber biblatex",
                "# Or enable auto-install in per-user MiKTeX Console (zero Administrator rights)",
            ],
        },
        "verify_command": "biber --version",
    },
    "python3": {
        "purpose": "Offline Python execution in KernelPad notebooks & automation scripts.",
        "install_dir": {
            "linux": "~/.local/share/uv/python",
            "darwin": "~/.local/share/uv/python",
            "windows": "%LOCALAPPDATA%\\Programs\\Python",
        },
        "commands": {
            "linux": [
                "curl -LsSf https://astral.sh/uv/install.sh | sh",
                "uv python install 3.12",
            ],
            "darwin": [
                "curl -LsSf https://astral.sh/uv/install.sh | sh",
                "uv python install 3.12",
            ],
            "windows": [
                "winget install --scope user --id Python.Python.3.12",
                "# Per-user install into %LOCALAPPDATA%\\Programs\\Python (no UAC/Admin prompt)",
            ],
        },
        "verify_command": "python3 --version",
    },
    "Rscript": {
        "purpose": "Offline R statistical computing & ggplot2 rendering in KernelPad notebooks.",
        "install_dir": {
            "linux": "~/.local/share/mamba/envs/mw-r",
            "darwin": "~/.local/share/mamba/envs/mw-r",
            "windows": "%USERPROFILE%\\micromamba\\envs\\mw-r",
        },
        "commands": {
            "linux": [
                "curl -L micro.mamba.pm/install.sh | bash",
                "micromamba create -y -n mw-r -c conda-forge r-base r-ggplot2",
            ],
            "darwin": [
                "curl -L micro.mamba.pm/install.sh | bash",
                "micromamba create -y -n mw-r -c conda-forge r-base r-ggplot2",
            ],
            "windows": [
                "winget install --scope user --id Mamba.Micromamba",
                "micromamba create -y -n mw-r -c conda-forge r-base r-ggplot2",
            ],
        },
        "verify_command": "Rscript --version",
    },
    "ollama": {
        "purpose": "Optional loopback-only (127.0.0.1:11434) local LLM inference for ScribeMind.",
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
}


def _normalize_guide_os(system_name: Optional[str]) -> str:
    raw = str(system_name or platform.system() or "Linux").strip().lower()
    if raw.startswith("win"):
        return "windows"
    if raw in ("darwin", "macos", "osx"):
        return "darwin"
    return "linux"


def build_optional_runtime_guide(
    system_name: Optional[str] = None,
    *,
    which_fn: Optional[Callable[[str], Optional[str]]] = None,
) -> Dict[str, Any]:
    """
    Inspect optional external runtimes (`pdflatex`, `biber`, `python3`, `Rscript`, `ollama`)
    and emit clear, strictly user-space (zero-sudo / zero-admin) installation guidance
    ONLY for runtimes that are currently missing.
    """
    os_key = _normalize_guide_os(system_name)
    probe = which_fn if callable(which_fn) else shutil.which

    runtimes: Dict[str, Dict[str, Any]] = {}
    available_runtimes: List[str] = []
    missing_runtimes: List[str] = []
    install_guides: Dict[str, Dict[str, Any]] = {}

    for rt in OPTIONAL_RUNTIMES:
        resolved = probe(rt)
        if not resolved and rt == "python3" and os_key == "windows":
            resolved = probe("python")
        is_present = bool(resolved)
        meta = _OPTIONAL_RUNTIME_METADATA[rt]
        runtimes[rt] = {
            "name": rt,
            "available": is_present,
            "path": _scrub_string_privacy(str(resolved)) if resolved else None,
            "purpose": meta["purpose"],
            "optional": True,
        }
        if is_present:
            available_runtimes.append(rt)
        else:
            missing_runtimes.append(rt)
            install_guides[rt] = {
                "runtime": rt,
                "purpose": meta["purpose"],
                "os": os_key,
                "rootless": True,
                "requires_sudo": False,
                "install_dir": meta["install_dir"][os_key],
                "commands": list(meta["commands"][os_key]),
                "verify_command": meta["verify_command"],
            }

    return {
        "ok": True,
        "os": os_key,
        "rootless_only": True,
        "checked_runtimes": list(OPTIONAL_RUNTIMES),
        "available_runtimes": available_runtimes,
        "missing_runtimes": missing_runtimes,
        "all_optional_present": len(missing_runtimes) == 0,
        "runtimes": runtimes,
        "install_guides": install_guides,
    }


def format_optional_runtime_guide(guide: Dict[str, Any]) -> str:
    """Render a concise plain-English user-space setup guide for missing optional runtimes."""
    lines = [
        f"HealthBeacon Optional Runtime Setup Guide (OS: {guide.get('os', 'unknown')} · Strictly User-Space / Zero-Sudo)",
        f"Available ({len(guide.get('available_runtimes', []))}/{len(guide.get('checked_runtimes', []))}): "
        + (", ".join(guide.get("available_runtimes", [])) or "none"),
    ]
    missing = guide.get("missing_runtimes") or []
    if not missing:
        lines.append("All optional runtimes (pdflatex, biber, python3, Rscript, ollama) are already available.")
        return "\n".join(lines)

    lines.append(f"Missing optional runtimes ({len(missing)}): {', '.join(missing)}")
    lines.append("Note: Multi-Writer core editing, vaults, and deterministic audits work 100% without these runtimes.")
    guides_map = guide.get("install_guides") or {}
    for rt in missing:
        g = guides_map.get(rt) or {}
        lines.append("")
        lines.append(f"[{rt}] {g.get('purpose', '')}")
        lines.append(f"  User-space directory: {g.get('install_dir', '')} (zero sudo / zero admin)")
        for cmd in g.get("commands") or []:
            lines.append(f"  $ {cmd}")
        lines.append(f"  Verify: {g.get('verify_command', '')}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint for HealthBeacon Doctor (`python -m multi_writer.core.doctor [--guide] [--json]`)."""
    parser = argparse.ArgumentParser(
        prog="multi_writer.core.doctor",
        description="Multi-Writer HealthBeacon Offline System Doctor & Optional Runtime Guide.",
    )
    parser.add_argument(
        "--guide",
        action="store_true",
        help="Inspect optional runtimes (pdflatex, biber, python3, Rscript, ollama) and print zero-sudo user-space install guidance for missing ones.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    parser.add_argument(
        "--project-dir",
        default=None,
        help="Optional project directory to inspect read-only.",
    )
    parser.add_argument(
        "--no-ollama",
        action="store_true",
        help="Skip local Ollama loopback probe during environment check.",
    )
    args = parser.parse_args(argv)

    if args.guide:
        guide = build_optional_runtime_guide()
        if args.json:
            print(json.dumps(guide, indent=2, sort_keys=True))
        else:
            print(format_optional_runtime_guide(guide))
        return 0

    doctor = MultiWriterDoctor()
    env_report = doctor.run_environment_checks(
        project_dir=args.project_dir,
        check_ollama=not args.no_ollama,
    )
    payload: Dict[str, Any] = {"environment": env_report}
    if args.project_dir:
        payload["project_inspection"] = doctor.inspect_project(args.project_dir)

    if args.json:
        print(json.dumps(_scrub_recursive(payload), indent=2, sort_keys=True))
    else:
        print(f"HealthBeacon Doctor Overall Status: {env_report['overall_status']}")
        for chk in env_report["checks"]:
            print(f"  [{chk['status']}] {chk['name']}: {chk['summary']}")
    return 0 if env_report["fail_count"] == 0 else 1


__all__ = [
    "StructuredErrorCode",
    "PrivilegedExecutionError",
    "ERROR_CATALOG",
    "OPTIONAL_RUNTIMES",
    "get_error_info",
    "format_error",
    "enforce_rootless_unprivileged",
    "MultiWriterDoctor",
    "build_optional_runtime_guide",
    "format_optional_runtime_guide",
    "main",
]

if __name__ == "__main__":
    sys.exit(main())
