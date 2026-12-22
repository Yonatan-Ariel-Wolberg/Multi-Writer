#!/usr/bin/env python3
"""
Multi-Writer — Offline Ollama Runtime & Model Bundle Builder
======================================================================
Module:       scripts/bundle_offline_ollama.py
Layer:        Packaging & Scripts
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (urllib, zipfile, tarfile, subprocess, socket, json)

Purpose:
    Builds a self-contained, rootless, air-gapped portable Ollama bundle for
    Windows, macOS, or Linux by downloading the official portable Ollama
    release, stripping multi-GB GPU runtimes in `--cpu-only-eco` mode,
    pre-packing a pure Apache-2.0 US/European model (`smollm2:1.7b`), and
    writing `BUNDLE_MANIFEST.json`.

Key Invariants & Design Notes:
    - Strictly rootless and stdlib-only: requires zero administrator privileges
      and zero third-party Python packages so CI release runners work cleanly.
    - Enforces Zip-Slip, Tar path-traversal, and symlink/hardlink escape guards
      BEFORE skipping or extracting any archive member.
    - Streams `.tar.zst` archives via `zstd -dc` (draining trailing tar zero
      blocks to avoid SIGPIPE) with automatic fallback to Python 3.14+ stdlib
      `compression.zstd`, `zstandard`, or `tar --zstd` pre-listing.
    - Restricts bundled catalog metadata to pure Apache-2.0 US/European models
      (`smollm2`, `granite3.1-dense`) and binds temporary `ollama serve` strictly
      to an ephemeral `127.0.0.1` loopback port.
"""

import argparse
import json
import os
import platform
import posixpath
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

BUILDER_VERSION = "1.3.1"
USER_AGENT = f"Multi-Writer-Builder/{BUILDER_VERSION}"
OLLAMA_LATEST_API_URL = "https://api.github.com/repos/ollama/ollama/releases/latest"
OLLAMA_LATEST_DOWNLOAD_BASE = "https://github.com/ollama/ollama/releases/latest/download"

PLATFORM_ASSET_CANDIDATES: Dict[str, Tuple[str, ...]] = {
    "windows": ("ollama-windows-amd64.zip",),
    "macos": ("ollama-darwin.tgz",),
    "linux": ("ollama-linux-amd64.tar.zst", "ollama-linux-amd64.tgz"),
}

# GPU backend runtime files/directories stripped when --cpu-only-eco is enabled.
# Keeps CPU runners (ggml-base, ggml-cpu-*, libggml-base, libggml-cpu-*) intact.
GPU_STRIP_TOKENS: Tuple[str, ...] = (
    "cuda",
    "cublas",
    "cudart",
    "cudnn",
    "nvrtc",
    "nvjitlink",
    "rocm",
    "hipblas",
    "rocblas",
    "hiprtc",
    "amdhip",
    "vulkan",
)

DEFAULT_MODEL = "smollm2:1.7b"

TRUSTED_MODEL_METADATA: Dict[str, Dict[str, str]] = {
    "smollm2": {
        "label": "SmolLM2",
        "license": "Apache-2.0",
        "origin": "Hugging Face (USA/France)",
    },
    "granite3.1-dense": {
        "label": "Granite 3.1 Dense",
        "license": "Apache-2.0",
        "origin": "IBM (USA)",
    },
}


def detect_platform(override: Optional[str] = None) -> str:
    """Normalize `--platform` or detect host platform ('windows', 'macos', 'linux')."""
    if override:
        norm = override.strip().lower()
        aliases = {
            "win": "windows",
            "win32": "windows",
            "windows": "windows",
            "darwin": "macos",
            "mac": "macos",
            "osx": "macos",
            "macos": "macos",
            "linux": "linux",
        }
        if norm not in aliases:
            raise ValueError(f"Unsupported platform {override!r}. Expected windows, macos, or linux.")
        return aliases[norm]

    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        return "windows"
    if sys_name == "darwin":
        return "macos"
    return "linux"


def should_strip_for_cpu_eco(member_path: str, cpu_only_eco: bool = True) -> bool:
    """
    Return True if an archive member is a GPU-specific runtime library/directory
    that should be stripped in `--cpu-only-eco` mode.
    """
    if not cpu_only_eco:
        return False
    normalized = str(member_path or "").replace("\\", "/").lower()
    parts = [p for p in normalized.split("/") if p and p != "."]
    for part in parts:
        for token in GPU_STRIP_TOKENS:
            if token in part:
                return True
    return False


def validate_safe_archive_member(member_name: str, dest_dir: str) -> str:
    """
    Guard against Zip-Slip and Tar path-traversal attacks.
    Returns the validated absolute target path strictly contained inside `dest_dir`.
    Raises ValueError on absolute paths, drive letters, `..` traversal, or escape.
    """
    if not member_name or not isinstance(member_name, str):
        raise ValueError("Archive member path must be a non-empty string.")

    raw = member_name.replace("\\", "/")
    if raw.startswith("/") or raw.startswith("//"):
        raise ValueError(f"Unsafe absolute archive member path: {member_name!r}")
    if len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha():
        raise ValueError(f"Unsafe drive-qualified archive member path: {member_name!r}")

    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts:
        raise ValueError(f"Empty normalized archive member path: {member_name!r}")
    if any(part == ".." for part in parts):
        raise ValueError(f"Unsafe archive traversal ('..') detected in: {member_name!r}")

    dest_real = os.path.realpath(os.path.abspath(dest_dir))
    candidate = os.path.abspath(os.path.join(dest_real, *parts))
    candidate_real = os.path.realpath(candidate)
    try:
        common = os.path.commonpath([dest_real, candidate_real])
    except ValueError as exc:
        raise ValueError(f"Archive member escapes destination root: {member_name!r}") from exc

    if common != dest_real:
        raise ValueError(f"Archive member escapes destination directory: {member_name!r}")
    return candidate


def _normalize_archive_relpath(member_name: str) -> Optional[str]:
    """Normalize an archive path to clean relative POSIX components, validating no traversal."""
    raw = str(member_name or "").replace("\\", "/")
    if raw.startswith("/") or raw.startswith("//"):
        raise ValueError(f"Unsafe absolute archive member path: {member_name!r}")
    if len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha():
        raise ValueError(f"Unsafe drive-qualified archive member path: {member_name!r}")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts:
        return None
    if any(part == ".." for part in parts):
        raise ValueError(f"Unsafe archive traversal ('..') detected in: {member_name!r}")
    return "/".join(parts)


def map_member_to_bundle_relpath(member_name: str, target_platform: str) -> Optional[str]:
    """
    Map an Ollama archive entry to the normalized `<out-dir>` layout:
      - `ollama` / `ollama.exe` -> `bin/ollama[.exe]`
      - `bin/...` -> `bin/...`
      - `lib/...` -> `lib/...` (preserving `lib/ollama` next to `bin/`)
      - Top-level runtime libraries (`*.dll`, `*.dylib`, `*.so*`, `*.metallib`) -> `bin/<name>`
      - Top-level LICENSE / README metadata -> `<name>`
    Returns None for entries that should be skipped (e.g., Windows GUI tray `ollama app.exe`).
    """
    rel = _normalize_archive_relpath(member_name)
    if not rel:
        return None

    parts = rel.split("/")
    lower_parts = [p.lower() for p in parts]
    basename = parts[-1]
    lower_base = basename.lower()

    # Skip optional desktop tray wrapper if present inside Windows zip
    if lower_base in ("ollama app.exe", "ollama_app.exe"):
        return None

    # Preserve lib/ollama/... (even if nested under a single wrapper directory)
    for idx in range(len(lower_parts) - 1):
        if lower_parts[idx] == "lib" and lower_parts[idx + 1] == "ollama":
            return "/".join(parts[idx:])

    if lower_parts[0] == "lib":
        return rel

    if lower_parts[0] == "bin":
        return rel

    # Locate the main CLI executable whether at root or nested
    expected_exe = "ollama.exe" if target_platform == "windows" else "ollama"
    if lower_base == expected_exe:
        return f"bin/{expected_exe}"

    # Root-level (or shallow) dynamic runtime libraries stay alongside bin/ollama[.exe]
    is_runtime_lib = (
        lower_base.endswith(".dll")
        or lower_base.endswith(".dylib")
        or lower_base.endswith(".so")
        or ".so." in lower_base
        or lower_base.endswith(".metallib")
    )
    if is_runtime_lib:
        return f"bin/{basename}"

    if len(parts) == 1 and (lower_base.startswith("license") or lower_base.startswith("readme")):
        return basename

    return None


def _build_github_headers(use_auth: bool = True) -> Dict[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    }
    if use_auth:
        token = (
            os.environ.get("OLLAMA_GITHUB_TOKEN")
            or os.environ.get("GITHUB_TOKEN")
            or os.environ.get("GH_TOKEN")
            or ""
        ).strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    return headers


def resolve_ollama_release_asset(
    target_platform: str,
    timeout: float = 30.0,
) -> Dict[str, str]:
    """
    Query `https://api.github.com/repos/ollama/ollama/releases/latest` (respecting
    GITHUB_TOKEN/GH_TOKEN if set, automatically retrying unauthenticated on 401/403,
    and falling back to GitHub Releases direct `/releases/latest/download/` URLs if
    API rate limits apply).
    """
    candidates = PLATFORM_ASSET_CANDIDATES[target_platform]

    release_data: Optional[Dict[str, Any]] = None
    attempts = [True, False] if _build_github_headers(True).get("Authorization") else [False]
    for use_auth in attempts:
        req = urllib.request.Request(
            OLLAMA_LATEST_API_URL,
            headers=_build_github_headers(use_auth=use_auth),
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    release_data = json.loads(resp.read().decode("utf-8"))
                    break
        except urllib.error.HTTPError as exc:
            if use_auth and exc.code in (401, 403):
                # Token may be scoped to another repository; retry unauthenticated
                continue
            break
        except Exception:
            break

    if isinstance(release_data, dict):
        tag_name = str(release_data.get("tag_name") or "latest")
        assets = release_data.get("assets") or []
        by_name = {
            str(a.get("name", "")): str(a.get("browser_download_url", ""))
            for a in assets
            if isinstance(a, dict)
        }
        for candidate in candidates:
            if candidate in by_name and by_name[candidate]:
                return {
                    "release_tag": tag_name,
                    "asset_name": candidate,
                    "download_url": by_name[candidate],
                    "resolution_source": "github_api",
                }

    # Direct fallback URL resolution without hitting the REST rate-limited API
    for candidate in candidates:
        direct_url = f"{OLLAMA_LATEST_DOWNLOAD_BASE}/{candidate}"
        req = urllib.request.Request(direct_url, headers={"User-Agent": USER_AGENT}, method="HEAD")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                final_url = resp.geturl()
                tag_name = _extract_tag_from_download_url(final_url) or "latest"
                return {
                    "release_tag": tag_name,
                    "asset_name": candidate,
                    "download_url": final_url,
                    "resolution_source": "direct_redirect",
                }
        except Exception:
            continue

    # Last-resort static fallback (prefers .tgz on Linux if .tar.zst probe failed)
    fallback_asset = candidates[-1]
    return {
        "release_tag": "latest",
        "asset_name": fallback_asset,
        "download_url": f"{OLLAMA_LATEST_DOWNLOAD_BASE}/{fallback_asset}",
        "resolution_source": "direct_fallback",
    }


def _extract_tag_from_download_url(url: str) -> Optional[str]:
    """Extract release tag (e.g. 'v0.6.5') from a resolved GitHub release download URL."""
    parts = urllib.parse.urlparse(url).path.split("/")
    for idx, seg in enumerate(parts):
        if seg == "download" and idx + 1 < len(parts):
            return parts[idx + 1]
    return None


def download_file(url: str, dest_path: str, retries: int = 3, timeout: float = 120.0) -> str:
    """Stream-download a remote URL to `dest_path` with retries."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Refusing non-HTTP(S) download URL: {url!r}")

    last_exc: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest_path, "wb") as out:
                shutil.copyfileobj(resp, out, length=1024 * 1024)
            if os.path.getsize(dest_path) > 0:
                return dest_path
            raise RuntimeError(f"Downloaded empty file from {url}")
        except Exception as exc:
            last_exc = exc
            if os.path.exists(dest_path):
                try:
                    os.unlink(dest_path)
                except OSError:
                    pass
            if attempt < retries:
                time.sleep(3 * attempt)
    raise RuntimeError(f"Failed to download {url} after {retries} attempts: {last_exc}")


def _validate_safe_symlink_target(link_path: str, link_target: str, dest_dir: str) -> None:
    """Ensure a tar symlink target stays strictly within `dest_dir`."""
    if not link_target or os.path.isabs(link_target) or link_target.replace("\\", "/").startswith("/"):
        raise ValueError(f"Unsafe absolute symlink target {link_target!r} for {link_path!r}")
    dest_real = os.path.realpath(os.path.abspath(dest_dir))
    resolved = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(link_path)), link_target))
    try:
        common = os.path.commonpath([dest_real, resolved])
    except ValueError as exc:
        raise ValueError(f"Symlink target escapes destination root: {link_target!r}") from exc
    if common != dest_real:
        raise ValueError(f"Symlink target escapes destination root: {link_target!r}")


def extract_zip_archive_safe(
    archive_path: str,
    out_dir: str,
    target_platform: str,
    cpu_only_eco: bool = True,
) -> Dict[str, Any]:
    """Safely extract an Ollama `.zip` archive with zip-slip guards and CPU-only Eco filtering."""
    os.makedirs(out_dir, exist_ok=True)
    extracted_files: List[str] = []
    stripped_files: List[str] = []

    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            member_name = info.filename
            # Always validate raw member path for traversal BEFORE filtering/skipping!
            validate_safe_archive_member(member_name, out_dir)
            if info.is_dir():
                continue

            if should_strip_for_cpu_eco(member_name, cpu_only_eco=cpu_only_eco):
                stripped_files.append(member_name)
                continue

            mapped_rel = map_member_to_bundle_relpath(member_name, target_platform)
            if not mapped_rel:
                continue

            target_path = validate_safe_archive_member(mapped_rel, out_dir)
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)

            unix_mode = (info.external_attr >> 16) & 0o777
            if unix_mode and os.name == "posix":
                os.chmod(target_path, unix_mode)
            extracted_files.append(mapped_rel)

    return {
        "extracted_count": len(extracted_files),
        "stripped_count": len(stripped_files),
        "extracted_files": extracted_files,
        "stripped_files": stripped_files,
    }


def _extract_tar_stream_safe(
    tf: tarfile.TarFile,
    out_dir: str,
    target_platform: str,
    cpu_only_eco: bool = True,
) -> Dict[str, Any]:
    """Safely extract members from an open TarFile (regular or streaming) with traversal guards."""
    os.makedirs(out_dir, exist_ok=True)
    extracted_files: List[str] = []
    stripped_files: List[str] = []

    for member in tf:
        member_name = member.name
        # Always validate raw path for traversal BEFORE skipping/filtering!
        if member_name.strip() in (".", "./", ""):
            continue
        validate_safe_archive_member(member_name, out_dir)

        if member.isdir():
            continue

        if should_strip_for_cpu_eco(member_name, cpu_only_eco=cpu_only_eco):
            stripped_files.append(member_name)
            continue

        if member.issym() and should_strip_for_cpu_eco(member.linkname, cpu_only_eco=cpu_only_eco):
            stripped_files.append(member_name)
            continue

        mapped_rel = map_member_to_bundle_relpath(member_name, target_platform)
        if not mapped_rel:
            continue

        target_path = validate_safe_archive_member(mapped_rel, out_dir)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)

        if member.isfile():
            src = tf.extractfile(member)
            if src is None:
                continue
            with src, open(target_path, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            if os.name == "posix":
                mode = (member.mode & 0o777) or 0o644
                os.chmod(target_path, mode)
            extracted_files.append(mapped_rel)
        elif member.issym():
            _validate_safe_symlink_target(target_path, member.linkname, out_dir)
            if os.path.lexists(target_path):
                os.unlink(target_path)
            os.symlink(member.linkname, target_path)
            extracted_files.append(mapped_rel)
        elif member.islnk():
            # Hard link inside archive -> verify target stays inside out_dir
            link_mapped = map_member_to_bundle_relpath(member.linkname, target_platform)
            if link_mapped:
                link_src = validate_safe_archive_member(link_mapped, out_dir)
                if os.path.exists(link_src):
                    if os.path.lexists(target_path):
                        os.unlink(target_path)
                    os.link(link_src, target_path)
                    extracted_files.append(mapped_rel)

    return {
        "extracted_count": len(extracted_files),
        "stripped_count": len(stripped_files),
        "extracted_files": extracted_files,
        "stripped_files": stripped_files,
    }


def extract_ollama_archive_safe(
    archive_path: str,
    out_dir: str,
    target_platform: str,
    cpu_only_eco: bool = True,
) -> Dict[str, Any]:
    """
    Dispatch safe extraction for `.zip`, `.tgz`/`.tar.gz`, `.tar`, and `.tar.zst`.
    For `.tar.zst`, streams `zstd -dc` directly through Python's `tarfile` reader
    so GPU blobs are skipped in-stream and every member passes traversal guards.
    """
    lower = archive_path.lower()
    if lower.endswith(".zip"):
        stats = extract_zip_archive_safe(archive_path, out_dir, target_platform, cpu_only_eco=cpu_only_eco)
    elif lower.endswith(".tar.zst") or lower.endswith(".tzst"):
        # Multi-tier .tar.zst decoder chain: external `zstd` CLI -> Python 3.14+ stdlib
        # `compression.zstd` -> third-party `zstandard` -> pre-validated `tar --zstd`.
        zstd_bin = shutil.which("zstd")
        if zstd_bin:
            # Capture stderr in a temp file rather than PIPE to avoid pipe deadlocks on large blobs
            with tempfile.TemporaryFile() as err_fh:
                proc = subprocess.Popen(
                    [zstd_bin, "-dc", archive_path],
                    stdout=subprocess.PIPE,
                    stderr=err_fh,
                )
                try:
                    assert proc.stdout is not None
                    # Use streaming mode ("r|") because pipes are non-seekable
                    with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
                        stats = _extract_tar_stream_safe(tf, out_dir, target_platform, cpu_only_eco=cpu_only_eco)
                    # Drain trailing tar zero-padding blocks (> pipe buffer) before closing stdout
                    # so `zstd` finishes cleanly with exit code 0 instead of dying on SIGPIPE
                    while proc.stdout.read(1024 * 1024):
                        pass
                    proc.stdout.close()
                    rc = proc.wait()
                    if rc != 0:
                        err_fh.seek(0)
                        stderr_data = err_fh.read().decode("utf-8", errors="replace")
                        raise RuntimeError(f"zstd decompression failed (exit {rc}): {stderr_data.strip()}")
                except Exception:
                    if proc.stdout is not None:
                        try:
                            proc.stdout.close()
                        except OSError:
                            pass
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                    raise
        else:
            # Prefer Python 3.14+ stdlib compression.zstd or pip zstandard when `zstd` CLI is absent
            py_zstd_stream = None
            try:
                from compression import zstd as _py_zstd  # type: ignore[import-not-found]
                py_zstd_stream = ("stdlib", _py_zstd)
            except ImportError:
                try:
                    import zstandard as _zstandard  # type: ignore[import-not-found]
                    py_zstd_stream = ("zstandard", _zstandard)
                except ImportError:
                    py_zstd_stream = None

            if py_zstd_stream is not None and py_zstd_stream[0] == "stdlib":
                with py_zstd_stream[1].open(archive_path, "rb") as zf:
                    with tarfile.open(fileobj=zf, mode="r|") as tf:
                        stats = _extract_tar_stream_safe(tf, out_dir, target_platform, cpu_only_eco=cpu_only_eco)
            elif py_zstd_stream is not None and py_zstd_stream[0] == "zstandard":
                dctx = py_zstd_stream[1].ZstdDecompressor()
                with open(archive_path, "rb") as raw_fh:
                    with dctx.stream_reader(raw_fh) as zf:
                        with tarfile.open(fileobj=zf, mode="r|") as tf:
                            stats = _extract_tar_stream_safe(tf, out_dir, target_platform, cpu_only_eco=cpu_only_eco)
            else:
                # Fallback: inspect tar --zstd -tf first for traversal, then extract into temp dir & filter
                tar_bin = shutil.which("tar")
                if not tar_bin:
                    raise RuntimeError("Neither `zstd`, Python zstd, nor `tar` is installed to extract .tar.zst archive.")
                listing = subprocess.run(
                    [tar_bin, "--zstd", "-tf", archive_path],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                with tempfile.TemporaryDirectory() as stage_dir:
                    for line in listing.stdout.splitlines():
                        entry = line.strip()
                        if entry and entry not in (".", "./"):
                            validate_safe_archive_member(entry, stage_dir)
                    subprocess.run([tar_bin, "--zstd", "-xf", archive_path, "-C", stage_dir], check=True)
                    stats = _copy_filtered_stage_tree(stage_dir, out_dir, target_platform, cpu_only_eco=cpu_only_eco)
    elif lower.endswith((".tgz", ".tar.gz")):
        with tarfile.open(archive_path, "r:gz") as tf:
            stats = _extract_tar_stream_safe(tf, out_dir, target_platform, cpu_only_eco=cpu_only_eco)
    elif lower.endswith(".tar"):
        with tarfile.open(archive_path, "r:") as tf:
            stats = _extract_tar_stream_safe(tf, out_dir, target_platform, cpu_only_eco=cpu_only_eco)
    else:
        raise ValueError(f"Unsupported Ollama archive format: {archive_path}")

    # Guarantee executable permissions on POSIX
    expected_bin = get_expected_ollama_binary(out_dir, target_platform)
    if os.path.isfile(expected_bin) and os.name == "posix":
        st = os.stat(expected_bin)
        os.chmod(expected_bin, st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    return stats


def _copy_filtered_stage_tree(
    stage_dir: str,
    out_dir: str,
    target_platform: str,
    cpu_only_eco: bool = True,
) -> Dict[str, Any]:
    """Copy a pre-validated staged directory into `out_dir` applying CPU-only Eco filtering."""
    os.makedirs(out_dir, exist_ok=True)
    extracted_files: List[str] = []
    stripped_files: List[str] = []

    for root, dirs, files in os.walk(stage_dir):
        rel_root = os.path.relpath(root, stage_dir).replace("\\", "/")
        if rel_root != "." and should_strip_for_cpu_eco(rel_root, cpu_only_eco=cpu_only_eco):
            stripped_files.append(rel_root)
            dirs[:] = []
            continue

        for fname in files:
            rel_posix = fname if rel_root == "." else posixpath.join(rel_root, fname)
            if should_strip_for_cpu_eco(rel_posix, cpu_only_eco=cpu_only_eco):
                stripped_files.append(rel_posix)
                continue
            mapped_rel = map_member_to_bundle_relpath(rel_posix, target_platform)
            if not mapped_rel:
                continue
            src_path = os.path.join(root, fname)
            dst_path = validate_safe_archive_member(mapped_rel, out_dir)
            os.makedirs(os.path.dirname(dst_path), exist_ok=True)
            if os.path.islink(src_path):
                link_target = os.readlink(src_path)
                _validate_safe_symlink_target(dst_path, link_target, out_dir)
                if os.path.lexists(dst_path):
                    os.unlink(dst_path)
                os.symlink(link_target, dst_path)
            else:
                shutil.copy2(src_path, dst_path)
            extracted_files.append(mapped_rel)

    return {
        "extracted_count": len(extracted_files),
        "stripped_count": len(stripped_files),
        "extracted_files": extracted_files,
        "stripped_files": stripped_files,
    }


def get_expected_ollama_binary(out_dir: str, target_platform: str) -> str:
    """Return expected path to the extracted portable Ollama executable."""
    exe_name = "ollama.exe" if target_platform == "windows" else "ollama"
    return os.path.join(os.path.abspath(out_dir), "bin", exe_name)


def _find_free_loopback_port() -> int:
    # Bind to port 0 on IPv4 loopback so the OS assigns an unused ephemeral port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_ollama_server(host: str, proc: subprocess.Popen, timeout_seconds: float = 30.0) -> None:
    """Poll `http://<host>/api/tags` until the temporary local Ollama daemon responds 200."""
    url = f"http://{host}/api/tags"
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Temporary `ollama serve` exited prematurely with code {proc.returncode}.")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except Exception:
            pass
        time.sleep(0.4)
    raise TimeoutError(f"Timed out after {timeout_seconds}s waiting for temporary `ollama serve` on {host}.")


def pull_and_verify_model(
    ollama_bin: str,
    models_dir: str,
    model: str,
    retries: int = 3,
) -> List[str]:
    """
    Start the extracted portable `ollama serve` on a free `127.0.0.1:<port>` loopback port
    with `OLLAMA_MODELS=<models_dir>`, pull `model` once, verify `ollama list`, and
    cleanly terminate the temporary server.
    """
    if not os.path.isfile(ollama_bin):
        raise FileNotFoundError(f"Portable Ollama executable not found at: {ollama_bin}")

    os.makedirs(models_dir, exist_ok=True)
    port = _find_free_loopback_port()
    host = f"127.0.0.1:{port}"

    env = os.environ.copy()
    env.update(
        {
            "OLLAMA_HOST": host,
            "OLLAMA_MODELS": os.path.abspath(models_dir),
            "OLLAMA_NUM_PARALLEL": "1",
            "OLLAMA_MAX_LOADED_MODELS": "1",
            "OLLAMA_NOHISTORY": "1",
            "DO_NOT_TRACK": "1",
        }
    )

    log_fd, log_path = tempfile.mkstemp(prefix="ollama_bundle_serve_", suffix=".log")
    proc: Optional[subprocess.Popen] = None
    try:
        with os.fdopen(log_fd, "wb") as log_fh:
            popen_kwargs: Dict[str, Any] = {
                "env": env,
                "stdout": log_fh,
                "stderr": subprocess.STDOUT,
                "cwd": os.path.dirname(os.path.abspath(ollama_bin)),
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen([ollama_bin, "serve"], **popen_kwargs)

            _wait_for_ollama_server(host, proc, timeout_seconds=30.0)

            last_err: Optional[Exception] = None
            for attempt in range(1, retries + 1):
                try:
                    pull_res = subprocess.run(
                        [ollama_bin, "pull", model],
                        env=env,
                        check=False,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                    if pull_res.returncode == 0:
                        last_err = None
                        break
                    raise RuntimeError(
                        f"`ollama pull {model}` failed (exit {pull_res.returncode}): "
                        f"{(pull_res.stderr or pull_res.stdout).strip()}"
                    )
                except Exception as exc:
                    last_err = exc
                    if attempt < retries:
                        time.sleep(5 * attempt)

            if last_err is not None:
                raise last_err

            list_res = subprocess.run(
                [ollama_bin, "list"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            listed_models: List[str] = []
            for idx, line in enumerate(list_res.stdout.splitlines()):
                stripped = line.strip()
                if not stripped:
                    continue
                if idx == 0 and stripped.upper().startswith("NAME"):
                    continue
                listed_models.append(stripped.split()[0])

            model_base = model.split(":")[0].lower()
            matched = any(
                m.lower() == model.lower() or m.lower().startswith(model_base + ":")
                for m in listed_models
            )
            if not matched:
                raise RuntimeError(
                    f"Model {model!r} was not reported by `ollama list`. Output:\n{list_res.stdout}"
                )

            manifests_dir = os.path.join(models_dir, "manifests")
            blobs_dir = os.path.join(models_dir, "blobs")
            if not (os.path.isdir(manifests_dir) and os.path.isdir(blobs_dir)):
                raise RuntimeError(
                    f"Expected Ollama model directories (`manifests/` and `blobs/`) missing in {models_dir}"
                )
            return listed_models
    except Exception:
        if os.path.isfile(log_path):
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    tail = fh.read()[-4000:]
                if tail.strip():
                    print("--- temporary ollama serve log tail ---", file=sys.stderr)
                    print(tail, file=sys.stderr)
            except OSError:
                pass
        raise
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception:
                    pass
        if os.name == "nt":
            time.sleep(0.5)
        try:
            if os.path.exists(log_path):
                os.unlink(log_path)
        except OSError:
            pass


def compute_directory_size_bytes(directory: str) -> int:
    """Recursively compute total file bytes under `directory` (excluding symlinks)."""
    total = 0
    for root, _, files in os.walk(directory):
        for fname in files:
            fpath = os.path.join(root, fname)
            if os.path.isfile(fpath) and not os.path.islink(fpath):
                total += os.path.getsize(fpath)
    return total


def build_license_metadata(model: str) -> Dict[str, str]:
    """Return license attribution dictionary for Ollama and the bundled model."""
    licenses: Dict[str, str] = {"Ollama": "MIT"}
    family = model.split(":")[0].strip().lower()
    if family in TRUSTED_MODEL_METADATA:
        meta = TRUSTED_MODEL_METADATA[family]
        licenses[meta["label"]] = meta["license"]
    else:
        licenses[model] = "See upstream model card"
    return licenses


def get_model_origin(model: str) -> str:
    """Return verified provenance origin for supported US/European offline models."""
    family = model.split(":")[0].strip().lower()
    if family in TRUSTED_MODEL_METADATA:
        return TRUSTED_MODEL_METADATA[family]["origin"]
    return "Custom user-specified model"


def is_commercial_safe_model(model: str) -> bool:
    """Return True if the model belongs to the pure Apache-2.0 US/European commercial-safe catalog."""
    family = model.split(":")[0].strip().lower()
    meta = TRUSTED_MODEL_METADATA.get(family)
    return bool(meta and meta.get("license") == "Apache-2.0")


def write_bundle_manifest(
    out_dir: str,
    *,
    ollama_release_tag: str,
    model: str,
    cpu_only_eco: bool,
    target_platform: str,
    asset_name: str = "",
    stripped_gpu_files: int = 0,
) -> Dict[str, Any]:
    """Write `<out-dir>/BUNDLE_MANIFEST.json` and return the manifest dictionary."""
    os.makedirs(out_dir, exist_ok=True)
    manifest_path = os.path.join(out_dir, "BUNDLE_MANIFEST.json")
    if os.path.exists(manifest_path):
        os.unlink(manifest_path)

    size_bytes = compute_directory_size_bytes(out_dir)
    manifest: Dict[str, Any] = {
        "schema_version": 1,
        "builder_version": BUILDER_VERSION,
        "platform": target_platform,
        "ollama_release_tag": ollama_release_tag,
        "ollama_asset_name": asset_name,
        "model": model,
        "model_origin": get_model_origin(model),
        "commercial_safe": is_commercial_safe_model(model),
        "cpu_only_eco": bool(cpu_only_eco),
        "bundle_size_bytes": size_bytes,
        "bundle_size_mb": round(size_bytes / (1024 * 1024), 2),
        "stripped_gpu_files": int(stripped_gpu_files),
        "licenses": build_license_metadata(model),
        "airgapped_ready": True,
    }
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")
    return manifest


def build_dry_run_plan(
    out_dir: str,
    model: str,
    target_platform: str,
    cpu_only_eco: bool,
) -> Dict[str, Any]:
    """Build a deterministic offline execution plan without performing network I/O."""
    abs_out = os.path.abspath(out_dir)
    candidates = list(PLATFORM_ASSET_CANDIDATES[target_platform])
    return {
        "dry_run": True,
        "builder_version": BUILDER_VERSION,
        "platform": target_platform,
        "model": model,
        "model_origin": get_model_origin(model),
        "commercial_safe": is_commercial_safe_model(model),
        "cpu_only_eco": bool(cpu_only_eco),
        "out_dir": abs_out,
        "expected_binary": get_expected_ollama_binary(abs_out, target_platform),
        "models_dir": os.path.join(abs_out, "models"),
        "manifest_path": os.path.join(abs_out, "BUNDLE_MANIFEST.json"),
        "release_api_url": OLLAMA_LATEST_API_URL,
        "asset_candidates": candidates,
        "fallback_urls": [f"{OLLAMA_LATEST_DOWNLOAD_BASE}/{name}" for name in candidates],
        "gpu_strip_tokens": list(GPU_STRIP_TOKENS) if cpu_only_eco else [],
        "licenses": build_license_metadata(model),
        "airgapped_ready": True,
    }


def build_offline_bundle(
    out_dir: str,
    model: str = DEFAULT_MODEL,
    target_platform: Optional[str] = None,
    cpu_only_eco: bool = True,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Orchestrate downloading, filtering, model pre-packing, and manifest generation."""
    resolved_platform = detect_platform(target_platform)
    abs_out = os.path.abspath(out_dir)

    if dry_run:
        return build_dry_run_plan(abs_out, model, resolved_platform, cpu_only_eco)

    asset_info = resolve_ollama_release_asset(resolved_platform)
    asset_name = asset_info["asset_name"]
    download_url = asset_info["download_url"]
    release_tag = asset_info["release_tag"]

    print(
        f"[bundle_offline_ollama] Platform={resolved_platform} "
        f"Tag={release_tag} Asset={asset_name} EcoCPU={cpu_only_eco} Model={model}"
    )

    with tempfile.TemporaryDirectory(prefix="mw_ollama_dl_") as tmp_dir:
        archive_path = os.path.join(tmp_dir, asset_name)
        print(f"[bundle_offline_ollama] Downloading {download_url} ...")
        download_file(download_url, archive_path)
        dl_mb = os.path.getsize(archive_path) / (1024 * 1024)
        print(f"[bundle_offline_ollama] Downloaded {asset_name} ({dl_mb:.1f} MB)")

        if os.path.exists(abs_out):
            shutil.rmtree(abs_out)
        os.makedirs(abs_out, exist_ok=True)

        print(f"[bundle_offline_ollama] Extracting safely into {abs_out} ...")
        extract_stats = extract_ollama_archive_safe(
            archive_path,
            abs_out,
            resolved_platform,
            cpu_only_eco=cpu_only_eco,
        )
        print(
            f"[bundle_offline_ollama] Extracted {extract_stats['extracted_count']} file(s), "
            f"stripped {extract_stats['stripped_count']} GPU file(s)."
        )

    ollama_bin = get_expected_ollama_binary(abs_out, resolved_platform)
    if not os.path.isfile(ollama_bin):
        raise FileNotFoundError(
            f"Expected portable Ollama binary not found after extraction: {ollama_bin}"
        )

    models_dir = os.path.join(abs_out, "models")
    print(f"[bundle_offline_ollama] Pulling {model} into {models_dir} via local loopback daemon ...")
    listed = pull_and_verify_model(ollama_bin, models_dir, model)
    print(f"[bundle_offline_ollama] Verified pre-packed models: {', '.join(listed)}")

    manifest = write_bundle_manifest(
        abs_out,
        ollama_release_tag=release_tag,
        model=model,
        cpu_only_eco=cpu_only_eco,
        target_platform=resolved_platform,
        asset_name=asset_name,
        stripped_gpu_files=extract_stats["stripped_count"],
    )
    print(
        f"[bundle_offline_ollama] Ready! Total bundle size: {manifest['bundle_size_mb']:.2f} MB "
        f"({os.path.join(abs_out, 'BUNDLE_MANIFEST.json')})"
    )
    return manifest


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Build a rootless, air-gapped portable Ollama + open-source model bundle "
            "for Multi-Writer."
        )
    )
    parser.add_argument(
        "--out-dir",
        default="ollama_bundle",
        help="Destination directory for the portable ollama_bundle/ (default: ollama_bundle)",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Ollama model tag to pre-pack for offline use (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--platform",
        choices=("windows", "macos", "linux"),
        default=None,
        help="Target OS platform (auto-detected if omitted)",
    )
    parser.add_argument(
        "--cpu-only-eco",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=(
            "Strip multi-GB CUDA/ROCm/Vulkan GPU runtime libraries to keep the bundle "
            "cool on CPU and under GitHub Releases' 2 GB asset limit (default: enabled)"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the build plan as JSON without performing any network download or extraction",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    result = build_offline_bundle(
        out_dir=args.out_dir,
        model=args.model,
        target_platform=args.platform,
        cpu_only_eco=args.cpu_only_eco,
        dry_run=args.dry_run,
    )
    if args.dry_run:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
