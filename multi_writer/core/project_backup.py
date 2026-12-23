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
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

MANIFEST_FILENAME = "BACKUP_MANIFEST.json"

_EXCLUDED_DIR_NAMES = frozenset({".recovery", "__pycache__", ".git", ".pytest_cache"})
_EXCLUDED_FILE_NAMES = frozenset({".multiwriter.lock", ".DS_Store", "Thumbs.db"})


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def create_project_backup(project_dir: str, output_zip_path: str) -> Dict[str, Any]:
    """
    Create an atomic, SHA-256 manifest-verified portable `.mwbackup.zip` archive
    of `project_dir` at `output_zip_path`.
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
            for dirpath, dirnames, filenames in os.walk(str(src_root)):
                dirnames[:] = sorted(d for d in dirnames if d not in _EXCLUDED_DIR_NAMES)
                for fn in sorted(filenames):
                    if fn in _EXCLUDED_FILE_NAMES or fn.endswith(".tmp"):
                        continue
                    abs_file = Path(dirpath) / fn
                    if abs_file.resolve() == dest_zip or abs_file.resolve() == tmp_path.resolve():
                        continue
                    if not abs_file.is_file():
                        continue
                    rel_posix = abs_file.relative_to(src_root).as_posix()
                    if rel_posix == MANIFEST_FILENAME:
                        continue
                    raw = abs_file.read_bytes()
                    digest = _sha256_bytes(raw)
                    zf.writestr(rel_posix, raw)
                    manifest_files.append({
                        "path": rel_posix,
                        "bytes": len(raw),
                        "sha256": digest,
                    })
                    total_bytes += len(raw)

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

        os.replace(str(tmp_path), str(dest_zip))
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise

    return {
        "backup_path": str(dest_zip),
        "file_count": len(manifest_files),
        "total_bytes": total_bytes,
        "archive_bytes": dest_zip.stat().st_size,
        "archive_sha256": _sha256_bytes(dest_zip.read_bytes()),
    }


def verify_project_backup(zip_path: str) -> Dict[str, Any]:
    """
    Fail-closed SHA-256 + Zip-Slip verification of a `.mwbackup.zip` archive.
    Returns `{"valid": bool, "errors": [...], "file_count": int, "manifest": dict}`.
    """
    archive = Path(zip_path).resolve()
    if not archive.is_file():
        return {"valid": False, "errors": [f"Backup file not found: {archive}"], "file_count": 0, "manifest": {}}

    errors: List[str] = []
    try:
        with zipfile.ZipFile(str(archive), "r") as zf:
            names = zf.namelist()
            for name in names:
                if name.endswith("/"):
                    continue
                if not _is_safe_relpath(name):
                    errors.append(f"Unsafe Zip-Slip archive member path blocked: {name!r}")

            if MANIFEST_FILENAME not in names:
                errors.append(f"Missing {MANIFEST_FILENAME} in backup archive.")
                return {"valid": False, "errors": errors, "file_count": 0, "manifest": {}}

            try:
                manifest = json.loads(zf.read(MANIFEST_FILENAME).decode("utf-8"))
            except Exception as exc:
                errors.append(f"Corrupt {MANIFEST_FILENAME}: {exc}")
                return {"valid": False, "errors": errors, "file_count": 0, "manifest": {}}

            entries = manifest.get("files")
            if not isinstance(entries, list):
                errors.append("Malformed manifest: 'files' must be a list.")
                return {"valid": False, "errors": errors, "file_count": 0, "manifest": manifest}

            expected_paths = set()
            for entry in entries:
                rel = str(entry.get("path", ""))
                want_sha = str(entry.get("sha256", "")).lower()
                if not _is_safe_relpath(rel):
                    errors.append(f"Unsafe manifest path blocked: {rel!r}")
                    continue
                expected_paths.add(rel)
                if rel not in names:
                    errors.append(f"Missing archived file declared in manifest: {rel}")
                    continue
                actual_sha = _sha256_bytes(zf.read(rel))
                if actual_sha.lower() != want_sha:
                    errors.append(f"SHA-256 tamper/corruption detected for {rel}: expected {want_sha}, got {actual_sha}")

            # Reject unexpected unlisted files injected into the zip outside manifest
            for name in names:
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
) -> Dict[str, Any]:
    """
    Verify SHA-256 integrity fail-closed and restore a `.mwbackup.zip` archive
    into `target_dir`. Refuses to overwrite non-empty directories unless `overwrite=True`.
    """
    verification = verify_project_backup(zip_path)
    if not verification["valid"]:
        raise ValueError("Refusing to restore invalid backup: " + "; ".join(verification["errors"]))

    dest_root = Path(target_dir).resolve()
    if dest_root.exists() and any(dest_root.iterdir()) and not overwrite:
        raise FileExistsError(
            f"Target restore directory is not empty: {dest_root}. Pass overwrite=True to replace."
        )

    dest_root.mkdir(parents=True, exist_ok=True)
    restored = 0
    with zipfile.ZipFile(str(Path(zip_path).resolve()), "r") as zf:
        for entry in verification["manifest"].get("files", []):
            rel = str(entry["path"])
            out_path = (dest_root / rel).resolve()
            # Double-check canonical containment before writing
            if os.path.commonpath([str(dest_root), str(out_path)]) != str(dest_root):
                raise ValueError(f"Path escape blocked during restore: {rel!r}")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(zf.read(rel))
            restored += 1

    return {
        "restored_dir": str(dest_root),
        "files_restored": restored,
        "verified": True,
    }
