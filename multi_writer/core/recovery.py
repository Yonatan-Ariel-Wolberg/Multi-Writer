"""
Multi-Writer — Crash Recovery Journal & Atomic Disk I/O Engine
======================================================================
Module:       multi_writer.core.recovery
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only

Purpose:
    Provides POSIX/Windows crash-safe file persistence (`atomic_write` and
    `atomic_write_bytes`) plus `CrashRecoveryJournal`, an emergency rolling
    journal that preserves unsaved drafts across power loss, OS reboots, or
    unexpected application termination.

Key Invariants & Design Notes:
    - All atomic writes follow the durable sequence: same-directory temp file
      -> flush + `os.fsync()` -> permission preservation -> `os.replace()` ->
      parent-directory `fsync()` so partial writes can never corrupt targets.
    - Journal clearing requires an explicit `committed=True` flag, and corrupt
      journal JSON is quarantined to a timestamped sidecar file rather than
      overwritten so salvageable prose is never destroyed.
"""

import os
import json
import time
import shutil
import logging
import tempfile
from typing import Dict, Any, Optional
from .logging_utils import get_logger, log_suppressed

logger = get_logger("core.recovery")


def _fsync_directory(dir_path: str) -> None:
    """Flushes parent directory metadata to durable storage (POSIX crash-consistency)."""
    if not dir_path or not hasattr(os, "O_RDONLY"):
        return
    flags = os.O_RDONLY
    # O_DIRECTORY prevents opening a non-directory path if replaced concurrently
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    dir_fd = None
    try:
        # Flush directory entry table so a prior os.replace() rename survives sudden power loss
        dir_fd = os.open(dir_path, flags)
        os.fsync(dir_fd)
    except OSError as exc:
        # Some filesystems/platforms (e.g. Windows or virtual mounts) do not permit fsync on directory FDs.
        log_suppressed(logger, f"Directory fsync unsupported for {dir_path}", exc)
    finally:
        if dir_fd is not None:
            try:
                os.close(dir_fd)
            except OSError as exc:
                log_suppressed(logger, f"Failed to close directory fd for {dir_path}", exc)


def atomic_write(filepath: str, content: str, encoding: str = "utf-8") -> None:
    """Atomically writes text content to disk via temp file, file fsync, atomic rename, and parent-dir fsync."""
    abs_path = os.path.abspath(filepath)
    dir_name = os.path.dirname(abs_path)
    os.makedirs(dir_name, exist_ok=True)

    # Capture existing POSIX permission bits because mkstemp() always creates files with 0o600
    existing_mode: Optional[int] = None
    try:
        if os.path.exists(abs_path):
            existing_mode = os.stat(abs_path).st_mode & 0o777
    except OSError:
        existing_mode = None

    # Create temporary file in binary mode to prevent Windows CRLF translation hazards
    prefix = f".{os.path.basename(abs_path)}.tmp_"
    fd, temp_path = tempfile.mkstemp(prefix=prefix, dir=dir_name, text=False)

    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
            f.write(content)
            # Flush Python userspace buffers before asking the OS kernel to fsync dirty pages
            f.flush()
            os.fsync(f.fileno())

        if existing_mode is not None:
            try:
                os.chmod(temp_path, existing_mode)
            except OSError as exc:
                log_suppressed(logger, f"Could not preserve POSIX mode on {temp_path}", exc)

        # Atomic replacement followed by parent-directory fsync to persist the rename entry
        os.replace(temp_path, abs_path)
        _fsync_directory(dir_name)
    except Exception:
        # Clean up orphaned temp file on failure so partial artifacts do not accumulate
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError as exc:
                log_suppressed(logger, f"Failed to clean up temp file {temp_path}", exc)
        raise


def atomic_write_bytes(filepath: str, content: bytes, mode: Optional[int] = None) -> None:
    """Atomically writes raw bytes to disk with file fsync, atomic rename, and parent-dir fsync."""
    abs_path = os.path.abspath(filepath)
    dir_name = os.path.dirname(abs_path)
    os.makedirs(dir_name, exist_ok=True)

    existing_mode: Optional[int] = None
    if mode is None:
        try:
            if os.path.exists(abs_path):
                existing_mode = os.stat(abs_path).st_mode & 0o777
        except OSError:
            existing_mode = None
    effective_mode = mode if mode is not None else existing_mode

    prefix = f".{os.path.basename(abs_path)}.tmp_"
    fd, temp_path = tempfile.mkstemp(prefix=prefix, dir=dir_name, text=False)

    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

        if effective_mode is not None:
            try:
                os.chmod(temp_path, effective_mode)
            except OSError as exc:
                log_suppressed(logger, f"Could not set POSIX mode on {temp_path}", exc)

        os.replace(temp_path, abs_path)
        _fsync_directory(dir_name)
    except Exception:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError as exc:
                log_suppressed(logger, f"Failed to clean up binary temp file {temp_path}", exc)
        raise


class CrashRecoveryJournal:
    """Maintains a rolling emergency journal of unsaved document drafts."""

    JOURNAL_FILENAME = ".recovery_journal.json"

    def __init__(self, project_dir: str):
        self.project_dir = os.path.abspath(project_dir)
        self.journal_path = os.path.join(self.project_dir, self.JOURNAL_FILENAME)
        self.last_error: Optional[Exception] = None

    def record_dirty_draft(self, doc_id: str, title: str, content: str) -> None:
        """Records an in-memory dirty draft into the emergency journal."""
        journal = self._read_journal()
        if not isinstance(journal.get("drafts"), dict):
            journal["drafts"] = {}
        journal["last_updated"] = time.time()
        journal["drafts"][doc_id] = {
            "title": title,
            "content": content,
            "timestamp": time.time(),
            "time_str": time.strftime("%Y-%m-%d %H:%M:%S")
        }
        self._write_journal(journal)

    def clear_doc(self, doc_id: str, committed: bool = True) -> bool:
        """
        Removes a document from the dirty journal only when explicitly committed.
        Returns True if the draft was cleared, False otherwise.
        """
        if not committed:
            return False
        journal = self._read_journal()
        drafts = journal.get("drafts", {})
        if doc_id in drafts:
            del drafts[doc_id]
            journal["last_updated"] = time.time()
            self._write_journal(journal)
            return True
        return False

    def clear_all(self, committed: bool = False) -> bool:
        """
        Wipes the recovery journal ONLY when committed=True (explicit clean commit/save).
        If committed is False, pending drafts are preserved untouched on disk.
        """
        if not committed:
            return False
        if os.path.exists(self.journal_path):
            try:
                os.remove(self.journal_path)
                _fsync_directory(self.project_dir)
                return True
            except OSError as exc:
                self.last_error = exc
                logger.error("Failed to remove recovery journal %s: %s", self.journal_path, exc)
                raise
        return True

    def archive_drafts(self) -> Optional[str]:
        """Archives the current recovery journal to a timestamped backup file without destroying data."""
        if not os.path.exists(self.journal_path):
            return None
        ts = int(time.time() * 1000)
        archive_path = os.path.join(self.project_dir, f".recovery_journal.archive.{ts}.json")
        shutil.copy2(self.journal_path, archive_path)
        _fsync_directory(self.project_dir)
        return archive_path

    def has_pending_recovery(self, mutate: bool = True) -> bool:
        """
        Checks if an uncommitted crash recovery journal exists with at least one draft.
        When `mutate=False`, corrupt journals are inspected read-only without renaming or
        quarantining files on disk.
        """
        if not os.path.exists(self.journal_path):
            return False
        journal = self._read_journal(mutate=mutate)
        return len(journal.get("drafts", {})) > 0

    def get_recoverable_drafts(self, mutate: bool = True) -> Dict[str, Dict[str, Any]]:
        journal = self._read_journal(mutate=mutate)
        drafts = journal.get("drafts", {})
        return drafts if isinstance(drafts, dict) else {}

    def _quarantine_corrupt_journal(self) -> Optional[str]:
        """Moves a corrupted journal file aside so potentially salvageable text is never overwritten."""
        if not os.path.exists(self.journal_path):
            return None
        ts = int(time.time() * 1000)
        quarantine_path = os.path.join(self.project_dir, f".recovery_journal.corrupt.{ts}.json")
        try:
            os.replace(self.journal_path, quarantine_path)
            _fsync_directory(self.project_dir)
            logger.warning("Quarantined corrupt crash recovery journal to %s", quarantine_path)
            return quarantine_path
        except OSError as exc:
            self.last_error = exc
            logger.error("Failed to quarantine corrupt journal %s: %s", self.journal_path, exc)
            raise

    def _read_journal(self, mutate: bool = True) -> Dict[str, Any]:
        if not os.path.exists(self.journal_path):
            self.last_error = None
            return {"drafts": {}, "last_updated": 0}
        try:
            with open(self.journal_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or not isinstance(data.get("drafts"), dict):
                raise ValueError("Invalid recovery journal schema")
            self.last_error = None
            return data
        except (json.JSONDecodeError, ValueError) as exc:
            # Quarantine malformed JSON instead of truncating so raw draft text remains recoverable
            self.last_error = exc
            if mutate:
                self._quarantine_corrupt_journal()
            return {"drafts": {}, "last_updated": 0}
        except OSError as exc:
            # Propagate transient/permission I/O failures so callers never treat unreadable storage as empty
            self.last_error = exc
            logger.error("Disk error reading crash recovery journal %s: %s", self.journal_path, exc)
            raise

    def _write_journal(self, data: Dict[str, Any]) -> None:
        try:
            atomic_write(self.journal_path, json.dumps(data, indent=2))
        except OSError as exc:
            self.last_error = exc
            logger.error("Disk error writing crash recovery journal %s: %s", self.journal_path, exc)
            raise
