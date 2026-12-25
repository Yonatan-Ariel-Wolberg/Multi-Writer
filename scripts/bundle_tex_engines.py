#!/usr/bin/env python3
"""
Multi-Writer — TeXAtelier & HealthBeacon: Pinned Offline TeX & Typst Bundler
==============================================================================
Module:       scripts/bundle_tex_engines.py
Layer:        Packaging & Supply Chain — TeXAtelier / HealthBeacon
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (argparse, hashlib, json, logging, os,
              pathlib, platform, posixpath, re, shutil, stat, tarfile,
              tempfile, urllib, zipfile)

Purpose:
    Stages rootless, commercial-safe, zero-install offline PDF compilers into
    `tex_bundle/` (MIT Tectonic and Apache-2.0 Typst) with a deterministic
    `tex_bundle_manifest.json` so bare-PC workstations compile native PDFs
    without system-wide TeX installations or administrator privileges.

Security & Rootless Invariants:
    - Strictly pinned SemVer releases (`PINNED_TECTONIC_VERSION`,
      `PINNED_TYPST_VERSION`) with fail-closed SHA-256 verification before
      extracting or staging archives (unless `--allow-unverified-dev` is set).
    - Enforces Zip-Slip and Tar path-traversal containment before inspecting
      or extracting any archive member; 100% rootless user-space staging.

Key Exports:
    - `get_default_tex_bundle_dir`, `detect_target_platform`,
      `validate_engine_version`, `get_pinned_download_spec`,
      `compute_file_sha256`, `parse_sha256sum_text`, `verify_artifact_sha256`
    - `validate_safe_archive_member`, `extract_engine_binary_from_archive`,
      `download_pinned_archive`, `stage_engine_binary`,
      `discover_local_engine_artifact`, `build_dry_run_plan`,
      `write_bundle_manifest`, `main`
"""

import argparse
import hashlib
import json
import logging
import os
import platform
import posixpath
import re
import shutil
import stat
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

BUILDER_VERSION = "1.4.0"
USER_AGENT = f"Multi-Writer-TeX-Bundler/{BUILDER_VERSION}"

# Explicit pinned commercial-safe compiler versions (NEVER floating `latest`)
PINNED_TECTONIC_VERSION = "0.15.0"
PINNED_TYPST_VERSION = "0.12.0"

PINNED_ENGINE_VERSIONS: Dict[str, str] = {
    "tectonic": PINNED_TECTONIC_VERSION,
    "typst": PINNED_TYPST_VERSION,
}

ENGINE_CATALOG: Dict[str, Dict[str, str]] = {
    "tectonic": {
        "name": "Tectonic",
        "license": "MIT",
        "commercial_safe": "true",
        "homepage": "https://tectonic-typesetting.github.io/",
        "repo": "tectonic-typesetting/tectonic",
        "tag_template": "tectonic@{version}",
        "download_base_template": "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic@{version}",
        "posix_bin": "tectonic",
        "windows_bin": "tectonic.exe",
    },
    "typst": {
        "name": "Typst",
        "license": "Apache-2.0",
        "commercial_safe": "true",
        "homepage": "https://typst.app/",
        "repo": "typst/typst",
        "tag_template": "v{version}",
        "download_base_template": "https://github.com/typst/typst/releases/download/v{version}",
        "posix_bin": "typst",
        "windows_bin": "typst.exe",
    },
}

# Cross-platform official release archive templates (keyed by engine -> platform)
PLATFORM_ARCHIVE_TEMPLATES: Dict[str, Dict[str, str]] = {
    "tectonic": {
        "linux": "tectonic-{version}-x86_64-unknown-linux-gnu.tar.gz",
        "macos": "tectonic-{version}-aarch64-apple-darwin.tar.gz",
        "macos-intel": "tectonic-{version}-x86_64-apple-darwin.tar.gz",
        "windows": "tectonic-{version}-x86_64-pc-windows-msvc.zip",
    },
    "typst": {
        "linux": "typst-x86_64-unknown-linux-musl.tar.xz",
        "macos": "typst-aarch64-apple-darwin.tar.xz",
        "macos-intel": "typst-x86_64-apple-darwin.tar.xz",
        "windows": "typst-x86_64-pc-windows-msvc.zip",
    },
}

# Optional built-in pinned SHA-256 table: {engine: {version: {asset_name: 64-hex}}}.
# Verification stays strictly fail-closed whenever an expected digest is absent
# from both this map and --checksums-file / --<engine>-sha256, unless
# --allow-unverified-dev is explicitly specified.
PINNED_ENGINE_SHA256: Dict[str, Dict[str, Dict[str, str]]] = {
    "tectonic": {
        PINNED_TECTONIC_VERSION: {},
    },
    "typst": {
        PINNED_TYPST_VERSION: {},
    },
}

_ARCHIVE_SUFFIXES: Tuple[str, ...] = (".tar.gz", ".tgz", ".tar.xz", ".txz", ".zip")
_SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9._-]+)?$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

_logger = logging.getLogger("multi_writer.scripts.bundle_tex_engines")


def _log_suppressed(context: str, exc: BaseException, level: int = logging.DEBUG) -> None:
    """Record a recovered/suppressed exception with structured context instead of silent `pass`."""
    _logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)


def get_default_tex_bundle_dir() -> Path:
    """Return the rootless user-space `tex_bundle/` path checked by `discover_tex_engines()`."""
    if sys.platform == "win32" or os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app) / "Multi-Writer" / "tex_bundle"
    return Path.home() / ".local" / "share" / "multi-writer" / "tex_bundle"


def detect_target_platform(override: Optional[str] = None) -> str:
    """Normalize `--platform` or detect host platform ('windows', 'macos', 'linux')."""
    if override:
        norm = str(override).strip().lower()
        aliases = {
            "win": "windows",
            "win32": "windows",
            "windows": "windows",
            "darwin": "macos",
            "mac": "macos",
            "osx": "macos",
            "macos": "macos",
            "macos-intel": "macos-intel",
            "macos-x86_64": "macos-intel",
            "darwin-x86_64": "macos-intel",
            "linux": "linux",
        }
        if norm not in aliases:
            raise ValueError(f"Unsupported platform {override!r}. Expected windows, macos, macos-intel, or linux.")
        return aliases[norm]
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        return "windows"
    if sys_name == "darwin":
        arch = platform.machine().lower()
        return "macos-intel" if arch in ("x86_64", "amd64") else "macos"
    return "linux"


def validate_engine_version(engine: str, version: str) -> str:
    """Validate that `version` is an explicit pinned SemVer version (rejects floating `latest`)."""
    key = str(engine or "").strip().lower()
    if key not in ENGINE_CATALOG:
        raise ValueError(f"Unsupported engine {engine!r}. Allowed: {', '.join(sorted(ENGINE_CATALOG))}")

    raw = str(version or "").strip()
    if not raw or raw.lower() == "latest":
        raise ValueError(
            f"Floating or empty version {version!r} is forbidden for {key}. "
            f"Use an explicit pinned version (e.g. {PINNED_ENGINE_VERSIONS[key]!r})."
        )
    if key == "tectonic" and raw.startswith("tectonic@"):
        raw = raw[len("tectonic@"):]
    elif raw.startswith("v"):
        raw = raw[1:]

    if not _SEMVER_RE.match(raw):
        raise ValueError(
            f"Invalid SemVer version {version!r} for {key}. Expected X.Y.Z (e.g. {PINNED_ENGINE_VERSIONS[key]!r})."
        )
    return raw


def get_pinned_download_spec(
    engine: str,
    target_platform: Optional[str] = None,
    version: Optional[str] = None,
) -> Dict[str, str]:
    """Return pinned release tag, archive filename, and HTTPS download URL (never `latest`)."""
    key = str(engine or "").strip().lower()
    if key not in ENGINE_CATALOG:
        raise ValueError(f"Unsupported engine {engine!r}. Allowed: {', '.join(sorted(ENGINE_CATALOG))}")
    plat = detect_target_platform(target_platform)
    ver = validate_engine_version(key, version or PINNED_ENGINE_VERSIONS[key])
    meta = ENGINE_CATALOG[key]
    asset_name = PLATFORM_ARCHIVE_TEMPLATES[key][plat].format(version=ver)
    tag = meta["tag_template"].format(version=ver)
    base_url = meta["download_base_template"].format(version=ver)
    return {
        "engine": key,
        "name": meta["name"],
        "license": meta["license"],
        "platform": plat,
        "version": ver,
        "release_tag": tag,
        "asset_name": asset_name,
        "download_url": f"{base_url}/{asset_name}",
    }


def compute_file_sha256(path: Path) -> str:
    """Compute streaming lowercase SHA-256 hex digest of a binary file."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def parse_sha256sum_text(manifest_text: str) -> Dict[str, str]:
    """Parse a standard `SHA256SUMS.txt` payload into `{basename: lowercase_sha256}`."""
    parsed: Dict[str, str] = {}
    for raw_line in str(manifest_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest = parts[0].strip().lower()
        if not _SHA256_HEX_RE.match(digest):
            continue
        raw_name = parts[1].strip().lstrip("*").replace("\\", "/")
        if raw_name.startswith("./"):
            raw_name = raw_name[2:]
        asset = posixpath.basename(raw_name)
        if asset:
            parsed[asset] = digest
    return parsed


def verify_artifact_sha256(
    artifact_path: Path,
    engine: str,
    asset_name: str,
    version: str,
    *,
    expected_sha256: Optional[str] = None,
    checksum_map: Optional[Dict[str, str]] = None,
    allow_unverified_dev: bool = False,
) -> Dict[str, Any]:
    """
    Fail-closed SHA-256 verification for a TeX engine archive or binary.

    Resolution order:
      1. Explicit `expected_sha256` (must be 64 lowercase/uppercase hex chars).
      2. `PINNED_ENGINE_SHA256[engine][version][asset_name]` (cross-checked against
         `checksum_map[asset_name]` if both are present).
      3. `checksum_map[asset_name]`.

    Raises ValueError on missing checksum, malformed digest, conflict, or mismatch
    unless `allow_unverified_dev=True` is explicitly provided.
    """
    key = str(engine or "").strip().lower()
    ver = validate_engine_version(key, version)
    src = Path(artifact_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Artifact for {key} not found: {src}")

    actual = compute_file_sha256(src)

    if allow_unverified_dev:
        print(
            f"[bundle_tex_engines] WARNING: --allow-unverified-dev enabled; "
            f"skipping SHA-256 verification for {key} {asset_name} ({actual})!",
            file=sys.stderr,
        )
        return {
            "verified": False,
            "actual_sha256": actual,
            "expected_sha256": None,
            "source": "allow_unverified_dev",
        }

    expected: Optional[str] = None
    source = ""

    if expected_sha256 is not None:
        cleaned = str(expected_sha256).strip().lower()
        if not _SHA256_HEX_RE.match(cleaned):
            raise ValueError(f"Invalid SHA-256 digest for {key} ({asset_name}): {expected_sha256!r}")
        expected = cleaned
        source = "explicit_expected_sha256"
    else:
        pinned = PINNED_ENGINE_SHA256.get(key, {}).get(ver, {}).get(asset_name)
        from_map = (checksum_map or {}).get(asset_name) or (checksum_map or {}).get(src.name)
        if pinned and from_map and pinned.lower() != from_map.lower():
            raise ValueError(
                f"SHA-256 supply-chain conflict for {key} {asset_name} ({ver}): "
                f"pinned={pinned.lower()} != checksum_map={from_map.lower()}"
            )
        if pinned:
            expected = pinned.lower()
            source = "pinned_checksum_map"
        elif from_map:
            expected = from_map.lower()
            source = "checksum_manifest"

    if not expected or not _SHA256_HEX_RE.match(expected):
        raise ValueError(
            f"Fail-closed SHA-256 gate: no verified SHA-256 checksum provided for {key} "
            f"({asset_name}, v{ver}). Supply --{key}-sha256 <64-hex> or --checksums-file "
            f"(or pass --allow-unverified-dev strictly for local development)."
        )

    if actual != expected:
        raise ValueError(
            f"SHA-256 mismatch for {key} ({asset_name}): expected {expected}, got {actual}"
        )

    return {
        "verified": True,
        "actual_sha256": actual,
        "expected_sha256": expected,
        "source": source,
    }


def validate_safe_archive_member(member_name: str, dest_dir: Path) -> Path:
    """Guard against Zip-Slip and Tar path-traversal attacks."""
    if not member_name or not isinstance(member_name, str):
        raise ValueError("Archive member name must be a non-empty string.")
    raw = member_name.replace("\\", "/")
    if raw.startswith("/") or raw.startswith("//"):
        raise ValueError(f"Unsafe absolute archive member path: {member_name!r}")
    if len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha():
        raise ValueError(f"Unsafe drive-qualified archive member path: {member_name!r}")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts:
        raise ValueError(f"Empty archive member path: {member_name!r}")
    if any(p == ".." for p in parts):
        raise ValueError(f"Unsafe archive traversal ('..') detected in: {member_name!r}")

    dest_real = Path(os.path.realpath(str(dest_dir)))
    candidate = dest_real.joinpath(*parts)
    candidate_real = Path(os.path.realpath(str(candidate)))
    try:
        common = Path(os.path.commonpath([str(dest_real), str(candidate_real)]))
    except ValueError as exc:
        raise ValueError(f"Archive member escapes destination root: {member_name!r}") from exc
    if common != dest_real:
        raise ValueError(f"Archive member escapes destination directory: {member_name!r}")
    return candidate


def _is_archive_path(path: Path) -> bool:
    low = path.name.lower()
    return any(low.endswith(sfx) for sfx in _ARCHIVE_SUFFIXES)


def extract_engine_binary_from_archive(
    engine: str,
    archive_path: Path,
    extract_dir: Path,
    *,
    target_platform: Optional[str] = None,
) -> Path:
    """
    Safely extract ONLY the target compiler binary (`tectonic[.exe]` or `typst[.exe]`)
    from a `.zip`, `.tar.gz`/`.tgz`, or `.tar.xz`/`.txz` archive with strict path-traversal guards.
    """
    key = str(engine or "").strip().lower()
    if key not in ENGINE_CATALOG:
        raise ValueError(f"Unsupported engine {engine!r}.")
    meta = ENGINE_CATALOG[key]
    plat = detect_target_platform(target_platform)
    wanted_names = {meta["windows_bin"].lower()} if plat == "windows" else {meta["posix_bin"].lower(), meta["windows_bin"].lower()}

    arc = Path(archive_path).resolve()
    if not arc.is_file():
        raise FileNotFoundError(f"Archive not found: {arc}")
    extract_dir = Path(extract_dir).resolve()
    extract_dir.mkdir(parents=True, exist_ok=True)

    low_name = arc.name.lower()
    found_path: Optional[Path] = None

    if low_name.endswith(".zip"):
        with zipfile.ZipFile(arc, "r") as zf:
            for info in zf.infolist():
                # Validate EVERY member path before skipping or extracting
                validate_safe_archive_member(info.filename, extract_dir)
                if info.is_dir():
                    continue
                # Reject symlinks inside zip archives
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    raise ValueError(f"Refusing symlink member in archive: {info.filename!r}")
                base = posixpath.basename(info.filename.replace("\\", "/")).lower()
                if base in wanted_names and found_path is None:
                    dest = extract_dir / (meta["windows_bin"] if base.endswith(".exe") else meta["posix_bin"])
                    with zf.open(info, "r") as src, dest.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=1024 * 1024)
                    found_path = dest
    elif low_name.endswith((".tar.gz", ".tgz", ".tar.xz", ".txz")):
        mode = "r:xz" if low_name.endswith((".tar.xz", ".txz")) else "r:gz"
        with tarfile.open(arc, mode) as tf:
            for member in tf.getmembers():
                if member.name.strip() in ("", ".", "./"):
                    continue
                validate_safe_archive_member(member.name, extract_dir)
                if member.issym() or member.islnk():
                    raise ValueError(f"Refusing link member in archive: {member.name!r}")
                if not member.isfile():
                    continue
                base = posixpath.basename(member.name.replace("\\", "/")).lower()
                if base in wanted_names and found_path is None:
                    src = tf.extractfile(member)
                    if src is None:
                        continue
                    dest = extract_dir / (meta["windows_bin"] if base.endswith(".exe") else meta["posix_bin"])
                    with src, dest.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=1024 * 1024)
                    found_path = dest
    else:
        raise ValueError(f"Unsupported archive format for {arc.name!r}")

    if found_path is None or not found_path.is_file():
        raise FileNotFoundError(
            f"Could not locate {key} executable ({', '.join(sorted(wanted_names))}) inside {arc.name}"
        )

    if os.name == "posix":
        cur_mode = found_path.stat().st_mode
        found_path.chmod(cur_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return found_path


def _validated_urlopen(req: urllib.request.Request, timeout: float):
    """Ensure every URL opened via urllib uses strictly HTTPS."""
    parsed = urllib.parse.urlparse(req.full_url)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Refusing non-HTTPS download URL: {req.full_url!r}")
    return urllib.request.urlopen(req, timeout=timeout)  # nosec B310


def download_pinned_archive(
    url: str,
    dest_path: Path,
    *,
    timeout: float = 120.0,
) -> Path:
    """Stream-download a pinned HTTPS compiler archive to `dest_path`."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Refusing non-HTTPS download URL: {url!r}")
    if "latest" in [seg.lower() for seg in parsed.path.split("/") if seg]:
        raise ValueError(f"Floating latest download URL is forbidden: {url!r}")

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with _validated_urlopen(req, timeout=timeout) as resp, dest_path.open("wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 1024)
    if not dest_path.is_file() or dest_path.stat().st_size == 0:
        raise RuntimeError(f"Downloaded empty archive from {url}")
    return dest_path


def stage_engine_binary(
    engine: str,
    source_binary: Path,
    target_dir: Path,
    *,
    expected_sha256: Optional[str] = None,
    dry_run: bool = False,
    version: Optional[str] = None,
    allow_unverified_dev: bool = False,
    require_sha256: bool = False,
    checksum_map: Optional[Dict[str, str]] = None,
    target_platform: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Stage a single verified engine binary or archive (`tectonic` or `typst`) into `target_dir`.

    When `source_binary` is a release archive (`.tar.gz`, `.tar.xz`, `.zip`) or
    `require_sha256=True`, SHA-256 verification fails closed unless `allow_unverified_dev=True`.
    """
    key = str(engine or "").strip().lower()
    if key not in ENGINE_CATALOG:
        raise ValueError(f"Unsupported engine {engine!r}. Allowed: {', '.join(sorted(ENGINE_CATALOG))}")

    meta = ENGINE_CATALOG[key]
    ver = validate_engine_version(key, version or PINNED_ENGINE_VERSIONS[key])
    src = Path(source_binary).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Source binary/archive for {key} not found: {src}")

    is_archive = _is_archive_path(src)
    must_verify = bool(require_sha256 or is_archive or expected_sha256 is not None)

    sha_verified = False
    sha_source = "unverified"
    source_sha = compute_file_sha256(src)

    if must_verify:
        v_res = verify_artifact_sha256(
            src,
            key,
            src.name,
            ver,
            expected_sha256=expected_sha256,
            checksum_map=checksum_map,
            allow_unverified_dev=allow_unverified_dev,
        )
        sha_verified = bool(v_res["verified"])
        sha_source = str(v_res["source"])

    plat = detect_target_platform(target_platform)
    with tempfile.TemporaryDirectory(prefix=f"mw_tex_stage_{key}_") as tmp_extract:
        if is_archive:
            bin_src = extract_engine_binary_from_archive(
                key, src, Path(tmp_extract), target_platform=plat
            )
            bin_sha = compute_file_sha256(bin_src)
            bin_bytes = bin_src.stat().st_size
        else:
            bin_src = src
            bin_sha = source_sha
            bin_bytes = src.stat().st_size

        is_win = (plat == "windows") or bin_src.suffix.lower() == ".exe"
        dest_name = meta["windows_bin"] if is_win else meta["posix_bin"]
        dest = Path(target_dir).resolve() / dest_name

        if not dry_run:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(bin_src), str(dest))
            if os.name == "posix":
                cur_mode = dest.stat().st_mode
                dest.chmod(cur_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    return {
        "engine": key,
        "name": meta["name"],
        "version": ver,
        "license": meta["license"],
        "commercial_safe": True,
        "filename": dest_name,
        "path": str(dest),
        "sha256": bin_sha,
        "source_sha256": source_sha,
        "sha256_verified": sha_verified,
        "sha256_source": sha_source,
        "bytes": bin_bytes,
        "staged": not dry_run,
    }


def discover_local_engine_artifact(local_dir: Path, engine: str, target_platform: str) -> Optional[Path]:
    """Locate a local binary or release archive for `engine` inside `local_dir`."""
    base = Path(local_dir).resolve()
    if not base.is_dir():
        return None
    meta = ENGINE_CATALOG[engine]
    preferred_bins = (
        [meta["windows_bin"], meta["posix_bin"]]
        if target_platform == "windows"
        else [meta["posix_bin"], meta["windows_bin"]]
    )
    for bname in preferred_bins:
        cand = base / bname
        if cand.is_file():
            return cand
    for item in sorted(base.iterdir()):
        if not item.is_file():
            continue
        low = item.name.lower()
        if low.startswith(engine) and _is_archive_path(item):
            return item
    return None


def build_dry_run_plan(
    target_dir: Path,
    engines: Sequence[str],
    *,
    target_platform: Optional[str] = None,
    versions: Optional[Dict[str, str]] = None,
    allow_unverified_dev: bool = False,
) -> Dict[str, Any]:
    """Return a deterministic JSON-serializable staging plan without network or disk writes."""
    plat = detect_target_platform(target_platform)
    ver_map = dict(PINNED_ENGINE_VERSIONS)
    if versions:
        ver_map.update(versions)
    specs = [
        get_pinned_download_spec(eng, target_platform=plat, version=ver_map.get(eng))
        for eng in engines
    ]
    return {
        "schema_version": 2,
        "builder_version": BUILDER_VERSION,
        "target_dir": str(Path(target_dir).resolve()),
        "platform": plat,
        "sha256_verification_required": not allow_unverified_dev,
        "allow_unverified_dev": bool(allow_unverified_dev),
        "engines": specs,
    }


def write_bundle_manifest(
    target_dir: Path,
    entries: Sequence[Dict[str, Any]],
    *,
    target_platform: Optional[str] = None,
) -> Path:
    """Write deterministic `tex_bundle_manifest.json` documenting staged engines and hashes."""
    target_dir = Path(target_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = target_dir / "tex_bundle_manifest.json"
    payload = {
        "schema_version": 2,
        "builder_version": BUILDER_VERSION,
        "platform": detect_target_platform(target_platform) if target_platform else platform.system().lower(),
        "arch": platform.machine().lower(),
        "pinned_versions": dict(PINNED_ENGINE_VERSIONS),
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "engines": list(entries),
    }
    manifest_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest_path


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage pinned, SHA-256 verified MIT Tectonic and Apache-2.0 Typst binaries into Multi-Writer's tex_bundle/."
    )
    parser.add_argument(
        "--target-dir",
        type=Path,
        default=get_default_tex_bundle_dir(),
        help="Destination rootless tex_bundle directory (default: user-space Multi-Writer tex_bundle).",
    )
    parser.add_argument(
        "--engines",
        default="tectonic,typst",
        help="Comma-separated engines to inspect or stage: tectonic,typst",
    )
    parser.add_argument(
        "--platform",
        default=None,
        help="Target OS platform for cross-platform archive resolution: linux, macos, windows.",
    )
    parser.add_argument(
        "--tectonic-version",
        default=PINNED_TECTONIC_VERSION,
        help=f"Pinned Tectonic version (default: {PINNED_TECTONIC_VERSION}). Floating 'latest' is forbidden.",
    )
    parser.add_argument(
        "--typst-version",
        default=PINNED_TYPST_VERSION,
        help=f"Pinned Typst version (default: {PINNED_TYPST_VERSION}). Floating 'latest' is forbidden.",
    )
    parser.add_argument("--local-tectonic", type=Path, default=None, help="Path to local Tectonic binary or archive to stage.")
    parser.add_argument("--local-typst", type=Path, default=None, help="Path to local Typst binary or archive to stage.")
    parser.add_argument("--from-local", type=Path, default=None, help="Directory containing local Tectonic/Typst binaries or release archives.")
    parser.add_argument("--download", action="store_true", help="Download pinned official archives over HTTPS with fail-closed SHA-256 verification.")
    parser.add_argument("--tectonic-sha256", default=None, help="Expected 64-hex SHA-256 digest for Tectonic binary or archive.")
    parser.add_argument("--typst-sha256", default=None, help="Expected 64-hex SHA-256 digest for Typst binary or archive.")
    parser.add_argument("--checksums-file", type=Path, default=None, help="Path to local SHA256SUMS.txt manifest for fail-closed verification.")
    parser.add_argument(
        "--allow-unverified-dev",
        action="store_true",
        help="Explicitly bypass fail-closed SHA-256 gate strictly for local development.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Plan staging and verify hashes without writing files.")
    parser.add_argument("--print-plan", action="store_true", help="Print JSON dry-run staging plan and exit.")
    args = parser.parse_args(argv)

    requested = [e.strip().lower() for e in str(args.engines).split(",") if e.strip()]
    for eng in requested:
        if eng not in ENGINE_CATALOG:
            print(f"[ERROR] Unknown engine: {eng}", file=sys.stderr)
            return 2

    plat = detect_target_platform(args.platform)
    versions: Dict[str, str] = {
        "tectonic": validate_engine_version("tectonic", args.tectonic_version),
        "typst": validate_engine_version("typst", args.typst_version),
    }

    if args.print_plan:
        plan = build_dry_run_plan(
            args.target_dir,
            requested,
            target_platform=plat,
            versions=versions,
            allow_unverified_dev=bool(args.allow_unverified_dev),
        )
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 0

    checksum_map: Dict[str, str] = {}
    if args.checksums_file is not None:
        if not args.checksums_file.is_file():
            print(f"[ERROR] Checksums file not found: {args.checksums_file}", file=sys.stderr)
            return 2
        checksum_map.update(parse_sha256sum_text(args.checksums_file.read_text(encoding="utf-8")))

    local_map: Dict[str, Optional[Path]] = {
        "tectonic": args.local_tectonic,
        "typst": args.local_typst,
    }
    sha_map: Dict[str, Optional[str]] = {
        "tectonic": args.tectonic_sha256,
        "typst": args.typst_sha256,
    }

    staged_entries: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="mw_tex_dl_") as dl_tmp:
        for eng in requested:
            src = local_map.get(eng)
            if src is None and args.from_local is not None:
                src = discover_local_engine_artifact(args.from_local, eng, plat)
            if src is None and args.download:
                spec = get_pinned_download_spec(eng, target_platform=plat, version=versions[eng])
                archive_dest = Path(dl_tmp) / spec["asset_name"]
                if args.dry_run:
                    print(
                        f"[PLAN] Would download {spec['name']} v{spec['version']} ({spec['license']}) "
                        f"from {spec['download_url']} (sha256_required={not args.allow_unverified_dev})"
                    )
                    continue
                src = download_pinned_archive(spec["download_url"], archive_dest)
            if src is None and args.from_local is None and not args.download:
                which_path = shutil.which(eng)
                if which_path:
                    src = Path(which_path)

            if src is None:
                meta = ENGINE_CATALOG[eng]
                print(
                    f"[INFO] {meta['name']} ({meta['license']}) not provided locally and not on PATH. "
                    f"Download pinned v{versions[eng]} from {meta['homepage']} and re-run with "
                    f"--local-{eng} <binary|archive> --{eng}-sha256 <sha256>."
                )
                continue

            require_sha = bool(
                args.download
                or args.from_local is not None
                or _is_archive_path(src)
                or sha_map.get(eng) is not None
            )
            entry = stage_engine_binary(
                eng,
                src,
                args.target_dir,
                expected_sha256=sha_map.get(eng),
                dry_run=bool(args.dry_run),
                version=versions[eng],
                allow_unverified_dev=bool(args.allow_unverified_dev),
                require_sha256=require_sha,
                checksum_map=checksum_map,
                target_platform=plat,
            )
            staged_entries.append(entry)
            verb = "Would stage" if args.dry_run else "Staged"
            print(
                f"[OK] {verb} {entry['name']} v{entry['version']} ({entry['license']}) -> "
                f"{entry['path']} (sha256={entry['sha256'][:16]}..., verified={entry['sha256_verified']})"
            )

    if staged_entries and not args.dry_run:
        mpath = write_bundle_manifest(args.target_dir, staged_entries, target_platform=plat)
        print(f"[OK] Wrote manifest: {mpath}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
