"""
Multi-Writer — SafeLedger: WAL Crash Recovery Journal & Atomic Disk I/O Engine
==============================================================================
Module:       multi_writer.core.recovery
Layer:        Core — SafeLedger Durability & Recovery
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only

Purpose:
    Provides POSIX/Windows crash-safe atomic persistence (`atomic_write`,
    `atomic_write_bytes`), the rolling `CrashRecoveryJournal` for unsaved
    drafts, and the Write-Ahead Transaction Journal (`WalProjectTransaction`,
    `recover_project_wal`) with verify-before-overwrite and startup rollback.

Security & Rootless Invariants:
    - Durable write protocol: same-directory temp file -> flush + `os.fsync()`
      -> permission preservation -> `os.replace()` -> directory `fsync()`.
    - Multi-file mutations persist fsynced pre-images and an `IN_PROGRESS` WAL
      journal before modifying live targets, rolling back LIFO on crash.
    - Corrupt journal JSON is quarantined rather than discarded; orphaned
      `.tmp.*` fragments are swept cleanly on recovery.

Key Exports:
    - `atomic_write`, `atomic_write_bytes`, `CrashRecoveryJournal`,
      `WalTransactionError`, `sweep_orphaned_temp_files`,
      `WalProjectTransaction`, `recover_project_wal`
"""

import os
import json
import time
import uuid
import shutil
import hashlib
import logging
import tempfile
import threading
import datetime
from typing import Dict, Any, List, Optional, Tuple
from .logging_utils import get_logger, log_suppressed

logger = get_logger("core.recovery")

_REPLACE_RETRY_ATTEMPTS = 5
_REPLACE_RETRY_BASE_SLEEP = 0.02


def _safe_replace_with_retry(src_path: str, dst_path: str) -> None:
    """Atomically replace `dst_path` with `src_path`, retrying transient Windows AV/sync locks."""
    for attempt in range(_REPLACE_RETRY_ATTEMPTS):
        try:
            os.replace(src_path, dst_path)
            return
        except PermissionError:
            if os.name != "nt" or attempt + 1 >= _REPLACE_RETRY_ATTEMPTS:
                raise
            time.sleep(_REPLACE_RETRY_BASE_SLEEP * (2 ** attempt))


def _make_short_temp_prefix(abs_path: str) -> str:
    """Build a bounded-length temp prefix so 240+ byte basenames never hit ENAMETOOLONG."""
    basename = os.path.basename(abs_path)
    if len(basename.encode("utf-8", errors="replace")) > 64:
        digest = hashlib.sha256(basename.encode("utf-8", errors="replace")).hexdigest()[:12]
        return f".{digest}.tmp_"
    return f".{basename}.tmp_"


def _contained_path(root_dir: str, target_path: str) -> Tuple[str, str]:
    """Verify `target_path` stays strictly inside `root_dir` without escaping via `..` or symlinks."""
    if "\x00" in str(target_path):
        raise ValueError("NUL byte detected in WAL target path.")
    real_root = os.path.realpath(root_dir)
    cand = target_path if os.path.isabs(target_path) else os.path.join(real_root, target_path)
    real_target = os.path.realpath(cand)
    try:
        common = os.path.commonpath([real_root, real_target])
    except ValueError as exc:
        raise ValueError(f"Cross-drive WAL path escape detected: {target_path!r}") from exc
    if common != real_root or real_target == real_root:
        raise ValueError(f"WAL target path escapes project root: {target_path!r}")
    rel_posix = os.path.relpath(real_target, real_root).replace("\\", "/")
    return real_target, rel_posix


def _sha256_file_bytes(filepath: str) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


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
    prefix = _make_short_temp_prefix(abs_path)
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
        _safe_replace_with_retry(temp_path, abs_path)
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

    prefix = _make_short_temp_prefix(abs_path)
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

        _safe_replace_with_retry(temp_path, abs_path)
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
    _locks_guard = threading.Lock()
    _project_locks: Dict[str, threading.RLock] = {}

    def __init__(self, project_dir: str):
        self.project_dir = os.path.abspath(project_dir)
        self.journal_path = os.path.join(self.project_dir, self.JOURNAL_FILENAME)
        self.last_error: Optional[Exception] = None
        with self._locks_guard:
            lock = self._project_locks.get(self.project_dir)
            if lock is None:
                lock = threading.RLock()
                self._project_locks[self.project_dir] = lock
            self._lock = lock

    def record_dirty_draft(self, doc_id: str, title: str, content: str) -> None:
        """Records an in-memory dirty draft into the emergency journal."""
        with self._lock:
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
        with self._lock:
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
        with self._lock:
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
        with self._lock:
            if not os.path.exists(self.journal_path):
                return None
            ts = int(time.time() * 1000)
            nonce = uuid.uuid4().hex[:6]
            archive_path = os.path.join(self.project_dir, f".recovery_journal.archive.{ts}.{nonce}.json")
            with open(self.journal_path, "rb") as fh:
                raw_bytes = fh.read()
            atomic_write_bytes(archive_path, raw_bytes)
            return archive_path

    def has_pending_recovery(self, mutate: bool = True) -> bool:
        """
        Checks if an uncommitted crash recovery journal exists with at least one draft.
        When `mutate=False`, corrupt journals are inspected read-only without renaming or
        quarantining files on disk.
        """
        with self._lock:
            if not os.path.exists(self.journal_path):
                return False
            journal = self._read_journal(mutate=mutate)
            return len(journal.get("drafts", {})) > 0

    def get_recoverable_drafts(self, mutate: bool = True) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            journal = self._read_journal(mutate=mutate)
            drafts = journal.get("drafts", {})
            return drafts if isinstance(drafts, dict) else {}

    def _quarantine_corrupt_journal(self) -> Optional[str]:
        """Moves a corrupted journal file aside so potentially salvageable text is never overwritten."""
        if not os.path.exists(self.journal_path):
            return None
        ts = int(time.time() * 1000)
        nonce = uuid.uuid4().hex[:6]
        quarantine_path = os.path.join(self.project_dir, f".recovery_journal.corrupt.{ts}.{nonce}.json")
        try:
            _safe_replace_with_retry(self.journal_path, quarantine_path)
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
            with open(self.journal_path, "r", encoding="utf-8-sig") as f:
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


# ==============================================================================
# Multi-File Crash-Safe Write-Ahead Log (WAL) Project Transactions
# ==============================================================================


WAL_JOURNAL_FILENAME = ".mw_journal.wal.json"
WAL_BACKUP_DIRNAME = ".mw_wal_backups"
_WAL_TEMP_SKIP_DIRS = frozenset({".git", "__pycache__", WAL_BACKUP_DIRNAME})


class WalTransactionError(RuntimeError):
    """Raised when a crash-safe WAL transaction fails validation, prepare, commit, or rollback."""


def _is_orphaned_temp_filename(filename: str) -> bool:
    """Identify orphaned Multi-Writer atomic write / backup temp artifacts safely."""
    if not filename:
        return False
    if ".tmp." in filename:
        return True
    if filename.startswith(".") and ".tmp_" in filename:
        return True
    if filename.startswith(".mwbackup_") and filename.endswith(".tmp"):
        return True
    if filename.startswith(".mw_docx_") and filename.endswith(".tmp.docx"):
        return True
    if filename.startswith(".mw_write_probe_") and filename.endswith(".tmp"):
        return True
    return False


def sweep_orphaned_temp_files(project_root: str) -> List[str]:
    """
    Remove orphaned `.tmp.*` / `.*.tmp_*` files left behind by interrupted writes
    anywhere under `project_root` (strictly skipping symlinks and `.git`).
    Returns sorted POSIX relative paths of removed temp files.
    """
    real_root = os.path.realpath(project_root)
    if not os.path.isdir(real_root):
        return []

    removed: List[str] = []
    touched_dirs: set = set()
    for dirpath, dirnames, filenames in os.walk(real_root, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _WAL_TEMP_SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d))
        )
        for fname in sorted(filenames):
            if not _is_orphaned_temp_filename(fname):
                continue
            full_path = os.path.join(dirpath, fname)
            if os.path.islink(full_path):
                continue
            try:
                os.unlink(full_path)
                rel = os.path.relpath(full_path, real_root).replace("\\", "/")
                removed.append(rel)
                touched_dirs.add(dirpath)
            except OSError as exc:
                log_suppressed(logger, f"Could not sweep orphaned temp file {full_path!r}", exc)

    for dpath in sorted(touched_dirs):
        _fsync_directory(dpath)
    return sorted(removed)


class WalProjectTransaction:
    """
    Crash-safe multi-file Write-Ahead Log (WAL) transaction for a project directory.

    Protocol:
      1. Stage one or more text/binary writes or deletes (`stage_write_text`,
         `stage_write_bytes`, `stage_delete`).
      2. `prepare()` computes pre-mutation SHA-256 digests and copies pre-mutation
         backup snapshots into `.mw_wal_backups/<tx_id>/` (fsynced), then writes
         an fsynced `.mw_journal.wal.json` with `"status": "IN_PROGRESS"` BEFORE
         touching any live project file.
      3. `commit()` applies every mutation via crash-safe same-dir temp + `os.fsync`
         + `os.replace` + parent-dir `fsync`, marks `.mw_journal.wal.json` as
         `"COMMITTED"`, and cleans up backup snapshots + journal.
      4. If a crash or exception interrupts mid-commit, calling `rollback()` or
         `recover_project_wal(project_root)` on startup restores every pre-existing
         file byte-for-byte (verifying pre-mutation SHA-256), removes any newly
         created partial files, and sweeps orphaned `.tmp.*` artifacts.
    """

    def __init__(
        self,
        project_root: str,
        *,
        tx_id: Optional[str] = None,
        auto_rollback: bool = True,
    ) -> None:
        self.project_root = os.path.realpath(project_root)
        os.makedirs(self.project_root, exist_ok=True)
        self.tx_id = str(tx_id or f"tx_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}")
        self.auto_rollback = bool(auto_rollback)
        self.journal_path = os.path.join(self.project_root, WAL_JOURNAL_FILENAME)
        self.backup_root = os.path.join(self.project_root, WAL_BACKUP_DIRNAME, self.tx_id)

        self._operations: List[Dict[str, Any]] = []
        self._manifest_entries: List[Dict[str, Any]] = []
        self._prepared: bool = False
        self._committed: bool = False
        self._rolled_back: bool = False

    def stage_write_text(
        self,
        path: str,
        content: str,
        *,
        encoding: str = "utf-8",
        mode: Optional[int] = None,
    ) -> str:
        """Stage an atomic UTF-8 text write inside `project_root`."""
        if self._prepared:
            raise WalTransactionError("Cannot stage new operations after WAL prepare().")
        abs_target, rel_posix = _contained_path(self.project_root, path)
        if rel_posix == WAL_JOURNAL_FILENAME or rel_posix.startswith(f"{WAL_BACKUP_DIRNAME}/"):
            raise WalTransactionError(f"Refusing to mutate reserved WAL path: {rel_posix!r}")
        raw_bytes = str(content).encode(encoding)
        self._operations.append({
            "op": "write",
            "abs_path": abs_target,
            "rel_path": rel_posix,
            "payload": raw_bytes,
            "mode": mode,
            "post_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        })
        return rel_posix

    def stage_write_bytes(
        self,
        path: str,
        data: bytes,
        *,
        mode: Optional[int] = None,
    ) -> str:
        """Stage an atomic binary write inside `project_root`."""
        if self._prepared:
            raise WalTransactionError("Cannot stage new operations after WAL prepare().")
        abs_target, rel_posix = _contained_path(self.project_root, path)
        if rel_posix == WAL_JOURNAL_FILENAME or rel_posix.startswith(f"{WAL_BACKUP_DIRNAME}/"):
            raise WalTransactionError(f"Refusing to mutate reserved WAL path: {rel_posix!r}")
        raw_bytes = bytes(data)
        self._operations.append({
            "op": "write",
            "abs_path": abs_target,
            "rel_path": rel_posix,
            "payload": raw_bytes,
            "mode": mode,
            "post_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        })
        return rel_posix

    def stage_delete(self, path: str) -> str:
        """Stage a file deletion inside `project_root` with rollback snapshot backup."""
        if self._prepared:
            raise WalTransactionError("Cannot stage new operations after WAL prepare().")
        abs_target, rel_posix = _contained_path(self.project_root, path)
        if rel_posix == WAL_JOURNAL_FILENAME or rel_posix.startswith(f"{WAL_BACKUP_DIRNAME}/"):
            raise WalTransactionError(f"Refusing to delete reserved WAL path: {rel_posix!r}")
        self._operations.append({
            "op": "delete",
            "abs_path": abs_target,
            "rel_path": rel_posix,
            "payload": None,
            "mode": None,
            "post_sha256": None,
        })
        return rel_posix

    def prepare(self) -> Dict[str, Any]:
        """
        Snapshot pre-mutation state + SHA-256 checksums and durably write
        `.mw_journal.wal.json` with `status="IN_PROGRESS"` BEFORE any live file changes.
        """
        if self._prepared:
            return {"tx_id": self.tx_id, "status": "IN_PROGRESS", "entries": list(self._manifest_entries)}
        if os.path.exists(self.journal_path):
            raise WalTransactionError(
                f"Active or unrecovered WAL journal already exists at {self.journal_path!r}; "
                "run recover_project_wal() first."
            )

        os.makedirs(self.backup_root, exist_ok=True)
        seen_rel: Dict[str, Dict[str, Any]] = {}
        manifest_entries: List[Dict[str, Any]] = []

        for idx, op in enumerate(self._operations):
            rel = op["rel_path"]
            abs_p = op["abs_path"]
            if rel in seen_rel:
                # Keep original pre-mutation snapshot if same file is staged multiple times
                seen_rel[rel]["post_sha256"] = op["post_sha256"]
                seen_rel[rel]["operation"] = op["op"]
                continue

            existed = os.path.isfile(abs_p)
            pre_sha: Optional[str] = None
            backup_rel: Optional[str] = None
            pre_mode: Optional[int] = None
            if existed:
                with open(abs_p, "rb") as fh:
                    orig_bytes = fh.read()
                pre_sha = hashlib.sha256(orig_bytes).hexdigest()
                try:
                    pre_mode = os.stat(abs_p).st_mode & 0o777
                except OSError:
                    pre_mode = None
                backup_name = f"{idx:04d}_{pre_sha[:16]}.bak"
                backup_abs = os.path.join(self.backup_root, backup_name)
                atomic_write_bytes(backup_abs, orig_bytes, mode=0o600)
                backup_rel = os.path.relpath(backup_abs, self.project_root).replace("\\", "/")

            entry = {
                "rel_path": rel,
                "operation": op["op"],
                "existed": existed,
                "pre_sha256": pre_sha,
                "pre_mode": pre_mode,
                "backup_rel": backup_rel,
                "post_sha256": op["post_sha256"],
            }
            seen_rel[rel] = entry
            manifest_entries.append(entry)

        _fsync_directory(self.backup_root)

        journal_doc = {
            "version": 1,
            "tx_id": self.tx_id,
            "status": "IN_PROGRESS",
            "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "backup_dir_rel": os.path.relpath(self.backup_root, self.project_root).replace("\\", "/"),
            "entries": manifest_entries,
        }
        atomic_write(self.journal_path, json.dumps(journal_doc, indent=2, sort_keys=True) + "\n")
        self._manifest_entries = manifest_entries
        self._prepared = True
        return journal_doc

    def commit(self, *, fail_after_steps: Optional[int] = None) -> Dict[str, Any]:
        """
        Durably prepare (if needed) and apply all staged file mutations atomically.
        `fail_after_steps` (testing hook) raises `WalTransactionError` after N mutations
        WITHOUT rolling back so crash recovery can be verified deterministically.
        """
        if self._committed:
            return {"ok": True, "tx_id": self.tx_id, "status": "COMMITTED", "applied": len(self._operations)}
        if self._rolled_back:
            raise WalTransactionError("Cannot commit a WAL transaction that has already been rolled back.")

        # WAL durability invariant: write and fsync the IN_PROGRESS journal + pre-images
        # BEFORE touching any live manuscript file, then apply each mutation atomically.
        journal_doc = self.prepare()
        applied = 0
        for op in self._operations:
            abs_p = op["abs_path"]
            if op["op"] == "write":
                atomic_write_bytes(abs_p, op["payload"], mode=op["mode"])
            elif op["op"] == "delete":
                if os.path.exists(abs_p):
                    os.unlink(abs_p)
                    _fsync_directory(os.path.dirname(abs_p))
            applied += 1
            if fail_after_steps is not None and applied >= int(fail_after_steps):
                raise WalTransactionError(
                    f"Simulated mid-write crash after {applied}/{len(self._operations)} WAL step(s)."
                )

        # Atomic state transition: flip journal status to COMMITTED before removing
        # pre-image backups so a power loss mid-cleanup never triggers false rollback.
        journal_doc["status"] = "COMMITTED"
        journal_doc["committed_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        atomic_write(self.journal_path, json.dumps(journal_doc, indent=2, sort_keys=True) + "\n")

        self._cleanup_wal_artifacts()
        self._committed = True
        return {"ok": True, "tx_id": self.tx_id, "status": "COMMITTED", "applied": applied}

    def rollback(self) -> Dict[str, Any]:
        """Roll back an in-progress WAL transaction using the durable pre-mutation snapshots."""
        if self._committed:
            raise WalTransactionError("Cannot roll back an already committed WAL transaction.")
        if not self._prepared and not os.path.exists(self.journal_path):
            self._rolled_back = True
            return {"ok": True, "tx_id": self.tx_id, "status": "ROLLED_BACK", "restored_files": [], "removed_new_files": []}
        res = recover_project_wal(self.project_root)
        self._rolled_back = True
        return {
            "ok": True,
            "tx_id": self.tx_id,
            "status": "ROLLED_BACK",
            "restored_files": res.get("restored_files", []),
            "removed_new_files": res.get("removed_new_files", []),
        }

    def _cleanup_wal_artifacts(self) -> None:
        if os.path.isdir(self.backup_root):
            shutil.rmtree(self.backup_root, ignore_errors=True)
        wal_parent = os.path.join(self.project_root, WAL_BACKUP_DIRNAME)
        if os.path.isdir(wal_parent):
            try:
                if not os.listdir(wal_parent):
                    os.rmdir(wal_parent)
            except OSError as exc:
                log_suppressed(logger, f"Could not remove empty WAL backup dir {wal_parent!r}", exc)
        if os.path.exists(self.journal_path):
            try:
                os.unlink(self.journal_path)
            except OSError as exc:
                log_suppressed(logger, f"Could not remove completed WAL journal {self.journal_path!r}", exc)
        _fsync_directory(self.project_root)

    def __enter__(self) -> "WalProjectTransaction":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        if exc_type is None:
            if not self._committed and not self._rolled_back:
                self.commit()
            return False
        if self.auto_rollback and not self._committed and not self._rolled_back:
            try:
                self.rollback()
            except Exception as rb_exc:
                log_suppressed(logger, f"WAL rollback failed during exception cleanup for {self.tx_id}", rb_exc)
        return False


def recover_project_wal(project_root: str) -> Dict[str, Any]:
    """
    Startup crash-recovery engine for Multi-Writer projects:
      1. Inspects `.mw_journal.wal.json` if present.
      2. Rolls back any incomplete `IN_PROGRESS` transaction byte-for-byte from
         its fsynced `.mw_wal_backups/` snapshots (verifying pre-mutation SHA-256)
         and removes newly created partial files.
      3. Finalizes/cleans up any lingering `COMMITTED` WAL artifacts.
      4. Quarantines corrupt WAL JSON rather than silently discarding it.
      5. Sweeps orphaned `.tmp.*` / `.*.tmp_*` temp files left after mid-write crashes.
    """
    real_root = os.path.realpath(project_root)
    result: Dict[str, Any] = {
        "recovered": False,
        "action": "clean",
        "tx_id": None,
        "restored_files": [],
        "removed_new_files": [],
        "swept_temp_files": [],
        "errors": [],
    }
    if not os.path.isdir(real_root):
        return result

    journal_path = os.path.join(real_root, WAL_JOURNAL_FILENAME)
    if os.path.isfile(journal_path):
        try:
            with open(journal_path, "r", encoding="utf-8-sig") as fh:
                journal = json.load(fh)
            if not isinstance(journal, dict):
                raise ValueError("WAL journal root must be a JSON object.")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            ts = int(time.time() * 1000)
            nonce = uuid.uuid4().hex[:6]
            q_path = os.path.join(real_root, f".mw_journal.wal.corrupt.{ts}.{nonce}.json")
            try:
                _safe_replace_with_retry(journal_path, q_path)
                _fsync_directory(real_root)
            except OSError as move_exc:
                log_suppressed(logger, f"Failed quarantining corrupt WAL journal {journal_path!r}", move_exc)
            result["recovered"] = True
            result["action"] = "quarantined_corrupt_wal"
            result["errors"].append(f"Corrupt WAL journal quarantined: {exc}")
            result["swept_temp_files"] = sweep_orphaned_temp_files(real_root)
            return result

        tx_id = str(journal.get("tx_id") or "")
        status = str(journal.get("status") or "").upper()
        backup_dir_rel = str(journal.get("backup_dir_rel") or "")
        entries = journal.get("entries") if isinstance(journal.get("entries"), list) else []
        result["tx_id"] = tx_id or None

        if status == "IN_PROGRESS":
            rollback_ok = True
            # Replay undo entries in strict LIFO (reverse) order so chained writes/deletes
            # restore the exact pre-transaction filesystem state bit-for-bit.
            for entry in reversed(entries):
                if not isinstance(entry, dict):
                    continue
                rel_path = str(entry.get("rel_path") or "")
                try:
                    abs_target, safe_rel = _contained_path(real_root, rel_path)
                except ValueError as path_exc:
                    result["errors"].append(str(path_exc))
                    rollback_ok = False
                    continue

                existed = bool(entry.get("existed"))
                if existed:
                    backup_rel = str(entry.get("backup_rel") or "")
                    pre_sha = str(entry.get("pre_sha256") or "").lower()
                    pre_mode = entry.get("pre_mode")
                    try:
                        abs_bak, _ = _contained_path(real_root, backup_rel)
                        with open(abs_bak, "rb") as bfh:
                            bak_bytes = bfh.read()
                        actual_sha = hashlib.sha256(bak_bytes).hexdigest()
                        if pre_sha and actual_sha != pre_sha:
                            raise WalTransactionError(
                                f"WAL backup checksum mismatch for {safe_rel!r}: expected {pre_sha[:12]}, got {actual_sha[:12]}."
                            )
                        mode_int = int(pre_mode) if isinstance(pre_mode, int) else None
                        atomic_write_bytes(abs_target, bak_bytes, mode=mode_int)
                        result["restored_files"].append(safe_rel)
                    except Exception as rb_exc:
                        rollback_ok = False
                        result["errors"].append(f"Failed restoring {safe_rel!r}: {rb_exc}")
                else:
                    if os.path.isfile(abs_target) and not os.path.islink(abs_target):
                        try:
                            os.unlink(abs_target)
                            _fsync_directory(os.path.dirname(abs_target))
                            result["removed_new_files"].append(safe_rel)
                        except OSError as rm_exc:
                            rollback_ok = False
                            result["errors"].append(f"Failed removing partial new file {safe_rel!r}: {rm_exc}")

            if rollback_ok:
                if backup_dir_rel:
                    try:
                        abs_bdir, _ = _contained_path(real_root, backup_dir_rel)
                        if os.path.isdir(abs_bdir):
                            shutil.rmtree(abs_bdir, ignore_errors=True)
                    except ValueError as exc:
                        log_suppressed(logger, f"Unsafe WAL backup dir ignored: {backup_dir_rel!r}", exc)
                wal_parent = os.path.join(real_root, WAL_BACKUP_DIRNAME)
                if os.path.isdir(wal_parent):
                    try:
                        if not os.listdir(wal_parent):
                            os.rmdir(wal_parent)
                    except OSError as exc:
                        log_suppressed(logger, f"Could not remove WAL parent dir {wal_parent!r}", exc)
                try:
                    os.unlink(journal_path)
                    _fsync_directory(real_root)
                except OSError as exc:
                    log_suppressed(logger, f"Could not remove rolled-back WAL journal {journal_path!r}", exc)

            result["recovered"] = True
            result["action"] = "rolled_back" if rollback_ok else "rollback_partial_error"

        elif status in ("COMMITTED", "ROLLED_BACK"):
            if backup_dir_rel:
                try:
                    abs_bdir, _ = _contained_path(real_root, backup_dir_rel)
                    if os.path.isdir(abs_bdir):
                        shutil.rmtree(abs_bdir, ignore_errors=True)
                except ValueError as exc:
                    log_suppressed(logger, f"Unsafe finalized WAL backup dir ignored: {backup_dir_rel!r}", exc)
            wal_parent = os.path.join(real_root, WAL_BACKUP_DIRNAME)
            if os.path.isdir(wal_parent):
                try:
                    if not os.listdir(wal_parent):
                        os.rmdir(wal_parent)
                except OSError as exc:
                    log_suppressed(logger, f"Could not prune WAL parent dir {wal_parent!r}", exc)
            try:
                os.unlink(journal_path)
                _fsync_directory(real_root)
            except OSError as exc:
                log_suppressed(logger, f"Could not remove finalized WAL journal {journal_path!r}", exc)
            result["recovered"] = True
            result["action"] = "finalized_committed" if status == "COMMITTED" else "finalized_rolled_back"

    swept = sweep_orphaned_temp_files(real_root)
    result["swept_temp_files"] = swept
    if swept and not result["recovered"]:
        result["recovered"] = True
        result["action"] = "swept_temp_files"
    return result
