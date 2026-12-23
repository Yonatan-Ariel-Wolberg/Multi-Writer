"""
Multi-Writer — SHA-256 Verified Portable Project Backup & Restore Engine
======================================================================
Module:       multi_writer.core.project_backup
Layer:        Core Storage & Safety
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (hashlib, json, os, pathlib, shutil, tempfile, zipfile, datetime)

Purpose:
    Creates atomic, tamper-evident portable `.mwbackup.zip` archives of an
    entire Multi-Writer project (manuscript documents, rolling snapshots,
    figures, BibTeX references, AI skills, reviews, chronology, Plottr, and
    Data Studio state) with a SHA-256 `BACKUP_MANIFEST.json`, and provides
    fail-closed Zip-Slip-hardened verification and one-click restore.

Key Invariants & Design Notes:
    - Excludes ephemeral lockfiles (`.multiwriter.lock`), crash journals
      (`.recovery/`), caches (`__pycache__/`), and `.tmp` files from backups.
    - Writes backups atomically via temporary file + `os.replace()`.
    - `verify_project_backup()` validates EVERY archive member against Zip-Slip
      traversal and recomputes EVERY file's SHA-256 against `BACKUP_MANIFEST.json`
      before `restore_project_backup()` writes a single byte to disk.
"""

import hashlib
import json
import os
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .recovery import _fsync_directory, atomic_write_bytes

MANIFEST_FILENAME = "BACKUP_MANIFEST.json"
MAX_FILES = 10000
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024  # 512 MiB
_STREAM_CHUNK_BYTES = 65536

_EXCLUDED_DIR_NAMES = frozenset({".recovery", "__pycache__", ".git", ".pytest_cache"})
_EXCLUDED_FILE_NAMES = frozenset({".multiwriter.lock", ".multiwriter.lock.reclaim", ".DS_Store", "Thumbs.db"})


def _is_excluded_file(filename: str) -> bool:
    if filename in _EXCLUDED_FILE_NAMES or filename.endswith(".tmp"):
        return True
    if filename.startswith(".recovery_journal") and filename.endswith(".json"):
        return True
    return False


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> Tuple[str, int]:
    """Stream-hash a file in 64 KiB chunks to avoid buffering large files in RAM."""
    hasher = hashlib.sha256()
    total = 0
    with open(str(path), "rb") as fh:
        while True:
            chunk = fh.read(_STREAM_CHUNK_BYTES)
            if not chunk:
                break
            hasher.update(chunk)
            total += len(chunk)
    return hasher.hexdigest(), total


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    unix_mode = (info.external_attr >> 16) & 0o170000
    return stat.S_ISLNK(unix_mode)


def _is_safe_relpath(rel_posix: str) -> bool:
    if not rel_posix or rel_posix.startswith("/") or rel_posix.startswith("\\"):
        return False
    norm = rel_posix.replace("\\", "/")
    if len(norm) >= 2 and norm[1] == ":" and norm[0].isalpha():
        return False
    parts = [p for p in norm.split("/") if p]
    if not parts or any(p in ("..", ".") for p in parts):
        return False
    return True


def _stream_zip_member_sha256(
    zf: zipfile.ZipFile,
    member_name: str,
    remaining_bytes: int,
) -> Tuple[str, int]:
    """
    Read a ZIP member incrementally enforcing an actual decompressed byte budget
    (defeats spoofed ZIP headers) and returning `(sha256_hex, actual_bytes)`.
    """
    hasher = hashlib.sha256()
    read_bytes = 0
    with zf.open(member_name, "r") as stream:
        while True:
            chunk = stream.read(_STREAM_CHUNK_BYTES)
            if not chunk:
                break
            read_bytes += len(chunk)
            if read_bytes > remaining_bytes:
                raise ValueError("Uncompressed archive byte limit exceeded (zip-bomb blocked)")
            hasher.update(chunk)
    return hasher.hexdigest(), read_bytes


def _read_zip_member_bounded(
    zf: zipfile.ZipFile,
    member_name: str,
    max_bytes: int,
) -> bytes:
    buf = bytearray()
    with zf.open(member_name, "r") as stream:
        while True:
            chunk = stream.read(_STREAM_CHUNK_BYTES)
            if not chunk:
                break
            if len(buf) + len(chunk) > max_bytes:
                raise ValueError(f"Archive member '{member_name}' exceeds maximum byte budget ({max_bytes})")
            buf.extend(chunk)
    return bytes(buf)


def create_project_backup(project_dir: str, output_zip_path: str) -> Dict[str, Any]:
    """
    Create an atomic, SHA-256 manifest-verified portable `.mwbackup.zip` archive
    of `project_dir` at `output_zip_path`.
    Excludes lockfiles, crash-recovery journals, and symlinks; fsyncs before atomic replace.
    """
    src_root = Path(project_dir).resolve()
    if not src_root.is_dir():
        raise FileNotFoundError(f"Project directory not found: {src_root}")

    dest_zip = Path(output_zip_path).resolve()
    dest_zip.parent.mkdir(parents=True, exist_ok=True)

    manifest_files: List[Dict[str, Any]] = []
    total_bytes = 0

    # Write atomically into same parent directory so os.replace() stays atomic
    fd, tmp_name = tempfile.mkstemp(prefix=".mwbackup_", suffix=".tmp", dir=str(dest_zip.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        with zipfile.ZipFile(str(tmp_path), "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for dirpath, dirnames, filenames in os.walk(str(src_root), followlinks=False):
                dirnames[:] = sorted(
                    d for d in dirnames
                    if d not in _EXCLUDED_DIR_NAMES
                    and not (Path(dirpath) / d).is_symlink()
                )
                for fn in sorted(filenames):
                    if _is_excluded_file(fn):
                        continue
                    abs_file = Path(dirpath) / fn
                    # Never follow symlinks (blocks exfiltrating external files into portable backups)
                    if abs_file.is_symlink():
                        continue
                    if abs_file.resolve() == dest_zip or abs_file.resolve() == tmp_path.resolve():
                        continue
                    if not abs_file.is_file():
                        continue
                    rel_posix = abs_file.relative_to(src_root).as_posix()
                    if rel_posix == MANIFEST_FILENAME:
                        continue
                    digest, fsize = _sha256_file(abs_file)
                    zf.write(str(abs_file), arcname=rel_posix)
                    manifest_files.append({
                        "path": rel_posix,
                        "bytes": fsize,
                        "sha256": digest,
                    })
                    total_bytes += fsize

            manifest_payload = {
                "schema_version": 1,
                "format": "multi-writer-portable-backup",
                "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "project_name": src_root.name,
                "file_count": len(manifest_files),
                "total_bytes": total_bytes,
                "files": manifest_files,
            }
            manifest_bytes = (json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
            zf.writestr(MANIFEST_FILENAME, manifest_bytes)

        # Fsync temp archive and parent directory around os.replace for crash durability
        with open(str(tmp_path), "rb+") as sync_fh:
            sync_fh.flush()
            os.fsync(sync_fh.fileno())
        os.replace(str(tmp_path), str(dest_zip))
        _fsync_directory(str(dest_zip.parent))
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise

    archive_sha256, archive_bytes = _sha256_file(dest_zip)
    return {
        "backup_path": str(dest_zip),
        "file_count": len(manifest_files),
        "total_bytes": total_bytes,
        "archive_bytes": archive_bytes,
        "archive_sha256": archive_sha256,
    }


def verify_project_backup(
    zip_path: str,
    *,
    max_files: int = MAX_FILES,
    max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES,
) -> Dict[str, Any]:
    """
    Fail-closed SHA-256 + Zip-Slip + Zip-Bomb + Duplicate-Member verification of a
    `.mwbackup.zip` archive.
    Returns `{"valid": bool, "errors": [...], "file_count": int, "manifest": dict}`.
    """
    archive = Path(zip_path).resolve()
    if not archive.is_file():
        return {"valid": False, "errors": [f"Backup file not found: {archive}"], "file_count": 0, "manifest": {}}

    errors: List[str] = []
    try:
        with zipfile.ZipFile(str(archive), "r") as zf:
            infos = zf.infolist()
            seen_names = set()
            file_member_count = 0

            for info in infos:
                name = info.filename
                if name in seen_names:
                    errors.append(f"Duplicate ZIP member name blocked: {name!r}")
                seen_names.add(name)

                if _is_zip_symlink(info):
                    errors.append(f"Symlink archive member blocked: {name!r}")

                if name.endswith("/"):
                    continue

                if name != MANIFEST_FILENAME:
                    file_member_count += 1

                if not _is_safe_relpath(name):
                    errors.append(f"Unsafe Zip-Slip archive member path blocked: {name!r}")

            if file_member_count > max_files:
                errors.append(
                    f"Archive exceeds maximum allowed file count ({file_member_count} > {max_files})."
                )
                return {"valid": False, "errors": errors, "file_count": file_member_count, "manifest": {}}

            if MANIFEST_FILENAME not in seen_names:
                errors.append(f"Missing {MANIFEST_FILENAME} in backup archive.")
                return {"valid": False, "errors": errors, "file_count": 0, "manifest": {}}

            manifest_budget = min(max_uncompressed_bytes, 32 * 1024 * 1024)
            try:
                manifest_raw = _read_zip_member_bounded(zf, MANIFEST_FILENAME, manifest_budget)
                manifest = json.loads(manifest_raw.decode("utf-8"))
            except Exception as exc:
                errors.append(f"Corrupt or oversized {MANIFEST_FILENAME}: {exc}")
                return {"valid": False, "errors": errors, "file_count": 0, "manifest": {}}

            entries = manifest.get("files")
            if not isinstance(entries, list):
                errors.append("Malformed manifest: 'files' must be a list.")
                return {"valid": False, "errors": errors, "file_count": 0, "manifest": manifest}

            if len(entries) > max_files:
                errors.append(
                    f"Manifest exceeds maximum allowed file count ({len(entries)} > {max_files})."
                )
                return {"valid": False, "errors": errors, "file_count": len(entries), "manifest": manifest}

            expected_paths = set()
            total_decompressed = 0
            for entry in entries:
                if not isinstance(entry, dict):
                    errors.append("Malformed manifest file entry.")
                    continue
                rel = str(entry.get("path", ""))
                want_sha = str(entry.get("sha256", "")).lower()
                if not _is_safe_relpath(rel):
                    errors.append(f"Unsafe manifest path blocked: {rel!r}")
                    continue
                if rel in expected_paths:
                    errors.append(f"Duplicate manifest entry blocked: {rel!r}")
                    continue
                expected_paths.add(rel)
                if rel not in seen_names:
                    errors.append(f"Missing archived file declared in manifest: {rel}")
                    continue
                remaining = max_uncompressed_bytes - total_decompressed
                try:
                    actual_sha, actual_bytes = _stream_zip_member_sha256(zf, rel, remaining)
                except ValueError as bomb_err:
                    errors.append(str(bomb_err))
                    return {"valid": False, "errors": errors, "file_count": len(entries), "manifest": manifest}
                total_decompressed += actual_bytes
                if actual_sha.lower() != want_sha:
                    errors.append(
                        f"SHA-256 tamper/corruption detected for {rel}: expected {want_sha}, got {actual_sha}"
                    )

            # Reject unexpected unlisted files injected into the zip outside manifest
            for name in seen_names:
                if name.endswith("/") or name == MANIFEST_FILENAME:
                    continue
                if name not in expected_paths:
                    errors.append(f"Unlisted archive member not in {MANIFEST_FILENAME}: {name}")

            return {
                "valid": len(errors) == 0,
                "errors": errors,
                "file_count": len(entries),
                "manifest": manifest,
            }
    except zipfile.BadZipFile as exc:
        return {"valid": False, "errors": [f"Invalid zip archive: {exc}"], "file_count": 0, "manifest": {}}


def restore_project_backup(
    zip_path: str,
    target_dir: str,
    *,
    overwrite: bool = False,
    max_files: int = MAX_FILES,
    max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES,
) -> Dict[str, Any]:
    """
    Verify SHA-256, Zip-Slip, Duplicate-Member, and Zip-Bomb limits fail-closed and restore
    a `.mwbackup.zip` archive into `target_dir` atomically.
    Refuses to overwrite non-empty directories unless `overwrite=True`.
    """
    verification = verify_project_backup(
        zip_path,
        max_files=max_files,
        max_uncompressed_bytes=max_uncompressed_bytes,
    )
    if not verification["valid"]:
        raise ValueError("Refusing to restore invalid backup: " + "; ".join(verification["errors"]))

    dest_root = Path(target_dir).resolve()
    if dest_root.exists() and any(dest_root.iterdir()) and not overwrite:
        raise FileExistsError(
            f"Target restore directory is not empty: {dest_root}. Pass overwrite=True to replace."
        )

    dest_root.mkdir(parents=True, exist_ok=True)
    restored = 0
    total_restored_bytes = 0
    with zipfile.ZipFile(str(Path(zip_path).resolve()), "r") as zf:
        for entry in verification["manifest"].get("files", []):
            rel = str(entry["path"])
            out_path = (dest_root / rel).resolve()
            # Double-check canonical containment before writing
            if os.path.commonpath([str(dest_root), str(out_path)]) != str(dest_root):
                raise ValueError(f"Path escape blocked during restore: {rel!r}")
            if out_path.is_symlink():
                raise ValueError(f"Refusing to overwrite symlink target during restore: {rel!r}")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            remaining = max_uncompressed_bytes - total_restored_bytes
            data = _read_zip_member_bounded(zf, rel, remaining)
            total_restored_bytes += len(data)
            atomic_write_bytes(str(out_path), data)
            restored += 1

    return {
        "restored_dir": str(dest_root),
        "files_restored": restored,
        "verified": True,
    }
