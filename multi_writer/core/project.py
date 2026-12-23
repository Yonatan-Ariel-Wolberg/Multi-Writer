"""
Multi-Writer — QuillBinder & SafeLedger: Project Container & Snapshot Manager
==============================================================================
Module:       multi_writer.core.project
Layer:        Core — QuillBinder / SafeLedger / ChronoDiff
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only; optional LGPLv3 `PySide6` `QStandardPaths`
              via `multi_writer.ui.qt_compat`

Purpose:
    Owns Multi-Writer's hierarchical project model (`MultiWriterProject`,
    `BinderItem`), QuillBinder CRUD/split/merge operations, SHA-256 verified
    content-deduplicated snapshots, orphan file repair, external-edit conflict
    detection, and cross-platform writable user workspace resolution.

Security & Rootless Invariants:
    - All paths and snapshot IDs pass through `PathSecurity.sanitize_filename`
      and `PathSecurity.safe_join` before disk I/O; saves deduplicate via
      SHA-256 and persist atomically via SafeLedger `atomic_write`.
    - `get_default_user_projects_dir()` rejects Program Files paths and runs a
      live probe to ensure rootless user-writable storage.
    - `restore_snapshot()` verifies snapshot SHA-256 and takes a pre-restore
      safety snapshot before modifying live prose.

Key Exports:
    - `ProjectLockError`, `ExternalEditConflictError`,
      `get_default_user_projects_dir`, `BinderItem`, `MultiWriterProject`
"""

import os
import sys
import json
import math
import uuid
import time
import shutil
import socket
import hashlib
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple
from .logging_utils import get_logger, log_suppressed
from .recovery import WAL_JOURNAL_FILENAME, atomic_write, recover_project_wal
from .security import PathSecurity, IntegrityAuditor

_logger = get_logger("core.project")


class ProjectLockError(RuntimeError):
    """Raised when another active process holds the advisory lock for a project directory."""

    def __init__(self, message: str, lock_info: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.lock_info: Dict[str, Any] = dict(lock_info or {})


class ExternalEditConflictError(RuntimeError):
    """Raised when a document file on disk changed externally since Multi-Writer last loaded/saved it."""

    def __init__(
        self,
        item_id: str,
        disk_hash: str,
        expected_hash: str,
        backup_path: Optional[str] = None,
    ):
        self.item_id = item_id
        self.disk_hash = disk_hash
        self.expected_hash = expected_hash
        self.backup_path = backup_path
        super().__init__(
            f"External modification detected for document '{item_id}' "
            f"(expected {expected_hash[:8]}, disk {disk_hash[:8]}). "
            f"External disk version safely backed up to: {backup_path or 'snapshots/'}"
        )


def _is_pid_alive(pid: int) -> bool:
    """Best-effort cross-platform PID liveness probe for stale lockfile reclamation."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


def _is_program_files_path(path: str) -> bool:
    """Return True if `path` resides inside a Windows Program Files directory (case-insensitive)."""
    if not path:
        return False
    # Check raw path, resolved abspath, and Windows ProgramFiles env vars to block UAC-protected installs
    raw = str(path)
    norm_raw = raw.replace("\\", "/").lower()
    raw_parts = [part for part in norm_raw.split("/") if part]
    if any(part in ("program files", "program files (x86)") for part in raw_parts):
        return True
    try:
        abs_norm = os.path.abspath(raw).replace("\\", "/").lower()
        abs_parts = [part for part in abs_norm.split("/") if part]
        if any(part in ("program files", "program files (x86)") for part in abs_parts):
            return True
    except Exception as exc:
        log_suppressed(_logger, f"abspath check failed for Program Files guard on {raw!r}", exc)
    for env_var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        pf = os.environ.get(env_var)
        if pf:
            pf_norm = os.path.abspath(pf).replace("\\", "/").rstrip("/").lower()
            cand_norm = os.path.abspath(raw).replace("\\", "/").rstrip("/").lower()
            if cand_norm == pf_norm or cand_norm.startswith(pf_norm + "/"):
                return True
    return False


def _probe_writable_dir(target: str) -> Optional[str]:
    """
    Create `target` if needed, reject Program Files paths, and verify real write+unlink
    permission using a temporary probe file (catches Windows Defender Controlled Folder
    Access and read-only ACLs where os.makedirs(..., exist_ok=True) silently succeeds).
    """
    if not target:
        return None
    resolved = os.path.abspath(os.path.expanduser(target))
    if _is_program_files_path(resolved):
        return None

    probe_path: Optional[str] = None
    try:
        os.makedirs(resolved, exist_ok=True)
        if not os.path.isdir(resolved):
            return None
        # Perform a real create+write+unlink probe because os.access/makedirs miss Windows CFA blocks
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=resolved,
            prefix=".mw_write_probe_",
            suffix=".tmp",
            delete=False,
        ) as fh:
            probe_path = fh.name
            fh.write(b"ok")
            fh.flush()
        os.unlink(probe_path)
        probe_path = None
        return resolved
    except (PermissionError, OSError):
        if probe_path and os.path.exists(probe_path):
            try:
                os.unlink(probe_path)
            except OSError as exc:
                log_suppressed(_logger, f"Failed to remove write-probe temp file {probe_path}", exc)
        return None


def get_default_user_projects_dir() -> str:
    """
    Returns a guaranteed writable directory for user projects outside Program Files.
    Prioritizes platform user Documents, then user Home, then %LOCALAPPDATA%\\Multi-Writer\\Projects
    on Windows, then ~/.multi_writer/Projects, and finally system Temp as a fallback.
    Every candidate is verified via a real temp-file create+unlink write probe.
    """
    # 1. Try Qt QStandardPaths via PySide6-first qt_compat if available
    try:
        from ..ui.qt_compat import QT_AVAILABLE, QtCore
        if QT_AVAILABLE and QtCore is not None:
            QStandardPaths = QtCore.QStandardPaths
            docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
            if docs and os.path.isdir(docs):
                verified = _probe_writable_dir(os.path.join(docs, "Multi-Writer Projects"))
                if verified:
                    return verified
    except Exception as exc:
        log_suppressed(_logger, "QStandardPaths Documents lookup unavailable", exc)

    # 2. Try Windows shell32 CSIDL_PERSONAL (5) if on Windows
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
                docs = buf.value
                if docs and os.path.isdir(docs):
                    verified = _probe_writable_dir(os.path.join(docs, "Multi-Writer Projects"))
                    if verified:
                        return verified
        except Exception as exc:
            log_suppressed(_logger, "Windows SHGetFolderPathW Documents lookup failed", exc)

    # 3. Try standard Path.home() / 'Documents'
    try:
        verified = _probe_writable_dir(
            os.path.join(str(Path.home()), "Documents", "Multi-Writer Projects")
        )
        if verified:
            return verified
    except Exception as exc:
        log_suppressed(_logger, "Home/Documents probe failed", exc)

    # 4. Try user home directly
    try:
        verified = _probe_writable_dir(
            os.path.join(str(Path.home()), "Multi-Writer Projects")
        )
        if verified:
            return verified
    except Exception as exc:
        log_suppressed(_logger, "Home directory probe failed", exc)

    # 5. Try %LOCALAPPDATA%\Multi-Writer\Projects (Windows standard writable app dir) before %TEMP%
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data and (sys.platform == "win32" or os.path.isdir(local_app_data)):
        verified = _probe_writable_dir(os.path.join(local_app_data, "Multi-Writer", "Projects"))
        if verified:
            return verified

    # 6. Try hidden AppData / Local Storage in user home
    try:
        verified = _probe_writable_dir(
            os.path.join(str(Path.home()), ".multi_writer", "Projects")
        )
        if verified:
            return verified
    except Exception as exc:
        log_suppressed(_logger, "Hidden ~/.multi_writer/Projects probe failed", exc)

    # 7. Fallback to system temp directory (verified writable)
    verified = _probe_writable_dir(os.path.join(tempfile.gettempdir(), "Multi-Writer", "Projects"))
    if verified:
        return verified

    # Final safety net if shared temp path is owned by another user
    return tempfile.mkdtemp(prefix="multi-writer-projects-")


def _coerce_tension_rating(value: Any) -> int:
    """Safely coerces int/float/numeric-string tension ratings into clamped [1, 10] range."""
    # Reject bool explicitly because bool subclasses int in Python (True == 1)
    if isinstance(value, bool) or value is None:
        return 5
    try:
        num = float(value)
        if math.isnan(num) or math.isinf(num):
            return 5
        return max(1, min(10, int(round(num))))
    except (TypeError, ValueError):
        return 5


class BinderItem:
    def __init__(self, item_id: str, title: str, item_type: str = "text",
                 parent_id: Optional[str] = None, children: Optional[List[str]] = None,
                 synopsis: str = "", notes: str = "", status: str = "To Do",
                 label: str = "None", target_words: int = 0,
                 # Fiction & Dramatic Metadata (yWriter 7/8 parity)
                 goal: str = "", conflict: str = "", outcome: str = "",
                 pov_character: str = "",
                 characters_present: Optional[List[str]] = None,
                 location: str = "",
                 items: Optional[List[str]] = None,
                 in_universe_day: int = 1,
                 in_universe_time: str = "",
                 duration_minutes: int = 0,
                 tension_rating: Any = 5,
                 is_unused: bool = False,
                 author: str = "",
                 last_edited_by: str = ""):
        self.id = item_id
        self.title = title
        self.type = item_type  # 'folder', 'text', 'character', 'location', 'research', 'trash'
        self.parent_id = parent_id
        self.children = list(children) if children is not None else []
        self.synopsis = synopsis
        self.notes = notes
        self.status = status  # 'To Do', 'In Progress', 'First Draft', 'Revised', 'Final'
        self.label = label    # 'Idea', 'Chapter', 'Scene', 'Important', 'Note'
        self.target_words = target_words
        # Dramatic & Chronological Metadata
        self.goal = goal
        self.conflict = conflict
        self.outcome = outcome
        self.pov_character = pov_character
        self.characters_present = list(characters_present) if characters_present is not None else []
        self.location = location
        self.items = list(items) if items is not None else []
        self.in_universe_day = in_universe_day
        self.in_universe_time = in_universe_time
        self.duration_minutes = duration_minutes
        self.tension_rating = _coerce_tension_rating(tension_rating)
        self.is_unused = bool(is_unused)
        self.author = str(author or "")
        self.last_edited_by = str(last_edited_by or author or "")
        self.created_at = time.time()
        self.updated_at = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "type": self.type,
            "parent_id": self.parent_id,
            "children": self.children,
            "synopsis": self.synopsis,
            "notes": self.notes,
            "status": self.status,
            "label": self.label,
            "target_words": self.target_words,
            "goal": self.goal,
            "conflict": self.conflict,
            "outcome": self.outcome,
            "pov_character": self.pov_character,
            "characters_present": self.characters_present,
            "location": self.location,
            "items": self.items,
            "in_universe_day": self.in_universe_day,
            "in_universe_time": self.in_universe_time,
            "duration_minutes": self.duration_minutes,
            "tension_rating": self.tension_rating,
            "is_unused": self.is_unused,
            "author": self.author,
            "last_edited_by": self.last_edited_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BinderItem":
        item = cls(
            item_id=data.get("id", str(uuid.uuid4())),
            title=data.get("title", "Untitled"),
            item_type=data.get("type", "text"),
            parent_id=data.get("parent_id"),
            children=data.get("children", []),
            synopsis=data.get("synopsis", ""),
            notes=data.get("notes", ""),
            status=data.get("status", "To Do"),
            label=data.get("label", "None"),
            target_words=data.get("target_words", 0),
            goal=data.get("goal", ""),
            conflict=data.get("conflict", ""),
            outcome=data.get("outcome", ""),
            pov_character=data.get("pov_character", ""),
            characters_present=data.get("characters_present", []),
            location=data.get("location", ""),
            items=data.get("items", []),
            in_universe_day=data.get("in_universe_day", 1),
            in_universe_time=data.get("in_universe_time", ""),
            duration_minutes=data.get("duration_minutes", 0),
            tension_rating=data.get("tension_rating", 5),
            is_unused=data.get("is_unused", False),
            author=data.get("author", ""),
            last_edited_by=data.get("last_edited_by", data.get("author", "")),
        )
        item.created_at = data.get("created_at", time.time())
        item.updated_at = data.get("updated_at", time.time())
        return item


class MultiWriterProject:
    """Represents a unified manuscript, research library, and plot project."""

    NON_MANUSCRIPT_TYPES = frozenset({"folder", "trash", "character", "location", "research"})

    def __init__(self, root_dir: str):
        self.root_dir = os.path.abspath(root_dir)
        self.docs_dir = os.path.join(self.root_dir, "docs")
        self.snapshots_dir = os.path.join(self.root_dir, "snapshots")
        self.assets_dir = os.path.join(self.root_dir, "assets")
        self.meta_file = os.path.join(self.root_dir, "project.json")
        self.binder_file = os.path.join(self.root_dir, "binder.json")
        self.plottr_file = os.path.join(self.root_dir, "plottr.json")
        self.references_file = os.path.join(self.root_dir, "references.json")
        self.characters_file = os.path.join(self.root_dir, "characters.json")
        self.lock_file = os.path.join(self.root_dir, ".multiwriter.lock")

        self.title = "Untitled Project"
        self.author = "Author"
        self.target_word_count = 50000
        self.created_at = time.time()
        self.items: Dict[str, BinderItem] = {}
        self.root_item_ids: List[str] = []
        self._dirty: bool = True
        self._dirty_docs: set = set()
        self._deleted_item_ids: set = set()
        self._text_hash_cache: Dict[str, str] = {}
        self._lock_acquired: bool = False
        self._lock_owner_id: str = str(uuid.uuid4())
        self.last_conflicts: List[Dict[str, Any]] = []

    def _write_lock_fd(self, fd: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, indent=2).encode("utf-8")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError as exc:
                    log_suppressed(_logger, f"fsync unsupported on lockfile {self.lock_file}", exc)
        except Exception:
            try:
                os.unlink(self.lock_file)
            except OSError as exc:
                log_suppressed(_logger, f"Failed to clean up partial lockfile {self.lock_file}", exc)
            raise

    def _try_open_exclusive_lock(self) -> Optional[int]:
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            return os.open(self.lock_file, flags, 0o600)
        except FileExistsError:
            return None

    def acquire_lock(self, *, force: bool = False, strict_same_process: bool = False) -> Dict[str, Any]:
        """
        Acquire an advisory `.multiwriter.lock` in `self.root_dir` atomically via
        `os.open(..., O_CREAT | O_EXCL | O_WRONLY)`.
        Automatically reclaims stale locks left by dead PIDs using an atomic reclaim guard;
        raises `ProjectLockError` if another live process (or another instance when
        `strict_same_process=True`) holds it, or if the existing lockfile is corrupt/unreadable.
        """
        os.makedirs(self.root_dir, exist_ok=True)
        my_pid = os.getpid()
        my_host = socket.gethostname()
        payload = {
            "pid": my_pid,
            "hostname": my_host,
            "owner_id": self._lock_owner_id,
            "acquired_at": time.time(),
            "app": "Multi-Writer",
        }

        if force:
            atomic_write(self.lock_file, json.dumps(payload, indent=2))
            self._lock_acquired = True
            return payload

        reclaim_lock_path = self.lock_file + ".reclaim"
        for attempt in range(8):
            fd = self._try_open_exclusive_lock()
            if fd is not None:
                self._write_lock_fd(fd, payload)
                self._lock_acquired = True
                return payload

            # Lockfile already exists; inspect atomically without treating corrupt files as unlocked
            try:
                with open(self.lock_file, "r", encoding="utf-8") as fh:
                    raw_text = fh.read()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise ProjectLockError(
                    f"Project '{self.root_dir}' has an unreadable lockfile ({exc}). "
                    "Close other sessions or pass force=True to take over.",
                    lock_info={},
                ) from exc

            existing: Optional[Dict[str, Any]] = None
            try:
                parsed = json.loads(raw_text) if raw_text.strip() else None
                if isinstance(parsed, dict) and parsed:
                    existing = parsed
            except (ValueError, TypeError):
                existing = None

            if existing is None:
                # Could be a concurrent creator mid-write right after O_CREAT|O_EXCL; retry briefly
                try:
                    age = time.time() - os.path.getmtime(self.lock_file)
                except OSError:
                    continue
                if age < 2.0 and attempt < 5:
                    time.sleep(0.02)
                    continue
                raise ProjectLockError(
                    f"Project '{self.root_dir}' has a corrupt or incomplete `.multiwriter.lock` file. "
                    "Verify no other Multi-Writer session is open and pass force=True to take over.",
                    lock_info={},
                )

            lock_pid = existing.get("pid")
            lock_host = existing.get("hostname", "")
            lock_owner = existing.get("owner_id", "")
            same_owner = bool(lock_owner and lock_owner == self._lock_owner_id)
            same_proc = (lock_pid == my_pid and lock_host == my_host)

            if same_owner:
                self._lock_acquired = True
                return existing

            if same_proc and not strict_same_process:
                # Transfer ownership in-process so previous instance's release_lock() won't delete our lock
                atomic_write(self.lock_file, json.dumps(payload, indent=2))
                self._lock_acquired = True
                return payload

            valid_pid = isinstance(lock_pid, int) and not isinstance(lock_pid, bool) and lock_pid > 0
            is_live = (
                (not valid_pid)
                or (lock_host != my_host)
                or _is_pid_alive(lock_pid)
                or (same_proc and strict_same_process)
            )
            if is_live:
                raise ProjectLockError(
                    f"Project '{self.root_dir}' is currently open in another Multi-Writer session "
                    f"(PID {lock_pid} on {lock_host or 'unknown host'}). "
                    "Close the other session or pass force=True to take over.",
                    lock_info=existing,
                )

            # Dead local PID: coordinate atomic stale-lock reclamation so concurrent reclaimers never race
            reclaim_flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
            if hasattr(os, "O_NOFOLLOW"):
                reclaim_flags |= os.O_NOFOLLOW
            try:
                rfd = os.open(reclaim_lock_path, reclaim_flags, 0o600)
                os.close(rfd)
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(reclaim_lock_path) > 10.0:
                        os.unlink(reclaim_lock_path)
                except OSError as exc:
                    log_suppressed(_logger, f"Stale reclaim lock probe failed for {reclaim_lock_path}", exc)
                time.sleep(0.02)
                continue

            try:
                # Re-verify lockfile still belongs to the same dead PID under the reclaim guard
                still_dead = False
                try:
                    with open(self.lock_file, "r", encoding="utf-8") as fh:
                        recheck = json.load(fh)
                    if (
                        isinstance(recheck, dict)
                        and recheck.get("pid") == lock_pid
                        and recheck.get("hostname", "") == my_host
                        and isinstance(lock_pid, int)
                        and not _is_pid_alive(lock_pid)
                    ):
                        still_dead = True
                except FileNotFoundError:
                    still_dead = False
                except (OSError, ValueError):
                    still_dead = False

                if still_dead:
                    try:
                        os.unlink(self.lock_file)
                    except FileNotFoundError as exc:
                        log_suppressed(_logger, f"Stale lockfile already removed: {self.lock_file}", exc)
                    fd2 = self._try_open_exclusive_lock()
                    if fd2 is not None:
                        self._write_lock_fd(fd2, payload)
                        self._lock_acquired = True
                        return payload
            finally:
                try:
                    os.unlink(reclaim_lock_path)
                except OSError as exc:
                    log_suppressed(_logger, f"Failed to unlink reclaim lock {reclaim_lock_path}", exc)

        raise ProjectLockError(
            f"Unable to acquire advisory lock for '{self.root_dir}' after contention retries.",
            lock_info=self.inspect_lock() or {},
        )

    def release_lock(self) -> bool:
        """Release `.multiwriter.lock` ONLY if currently owned by this instance."""
        if not os.path.exists(self.lock_file):
            self._lock_acquired = False
            return False
        try:
            with open(self.lock_file, "r", encoding="utf-8") as fh:
                existing = json.load(fh)
            if isinstance(existing, dict):
                lock_owner = existing.get("owner_id")
                if lock_owner and lock_owner != self._lock_owner_id:
                    self._lock_acquired = False
                    return False
                if not lock_owner and existing.get("pid") != os.getpid():
                    self._lock_acquired = False
                    return False
            os.unlink(self.lock_file)
            self._lock_acquired = False
            return True
        except (OSError, ValueError):
            self._lock_acquired = False
            return False

    def inspect_lock(self) -> Optional[Dict[str, Any]]:
        """Return parsed `.multiwriter.lock` metadata if present, else None."""
        if not os.path.exists(self.lock_file):
            return None
        try:
            with open(self.lock_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def mark_dirty(self) -> None:
        """Marks the project metadata/binder as having unsaved changes."""
        self._dirty = True

    @classmethod
    def create_with_fallback(cls, target_dir: str, title: str = "My Manuscript", template: str = "novel") -> "MultiWriterProject":
        """
        Attempts to initialize a project in target_dir. If target_dir is inside Program Files
        or raises PermissionError/OSError, falls back safely to a guaranteed writable user
        directory in Documents, LocalAppData, or Temp.
        """
        try:
            if _is_program_files_path(target_dir):
                raise PermissionError(f"Refusing to create project inside protected directory: {target_dir}")
            proj = cls(target_dir)
            proj.initialize_new(title=title, template=template)
            return proj
        except FileExistsError:
            raise
        except (PermissionError, OSError):
            safe_dir = os.path.join(get_default_user_projects_dir(), "My_Manuscript")
            proj = cls(safe_dir)
            if not os.path.lexists(proj.meta_file) and not os.path.lexists(proj.lock_file):
                proj.initialize_new(title=title, template=template)
            else:
                proj.load()
            return proj

    def initialize_new(
        self,
        title: str = "New Manuscript",
        template: str = "novel",
        force_overwrite: bool = False,
    ):
        """
        Initializes a new project directory structure with templates.
        Refuses to overwrite an existing `project.json` or `.multiwriter.lock`
        unless `force_overwrite=True`, and cleanly acquires the advisory lock.
        """
        if not force_overwrite and (os.path.lexists(self.meta_file) or os.path.lexists(self.lock_file)):
            raise FileExistsError(
                f"Refusing to overwrite existing project or active lockfile in '{self.root_dir}'. "
                "Pass force_overwrite=True to overwrite explicitly."
            )

        os.makedirs(self.root_dir, exist_ok=True)
        self.acquire_lock(force=force_overwrite)
        try:
            os.makedirs(self.docs_dir, exist_ok=True)
            os.makedirs(self.snapshots_dir, exist_ok=True)
            os.makedirs(self.assets_dir, exist_ok=True)

            self.title = title
            self.items = {}
            self.root_item_ids = []
            self._deleted_item_ids.clear()
            self._text_hash_cache.clear()
            self._dirty_docs.clear()
            self.last_conflicts.clear()
            self._dirty = True

            if template == "novel":
                self._setup_novel_template()
            elif template == "academic":
                self._setup_academic_template()
            elif template in ("empty", "none"):
                pass
            else:
                from .template_library import TemplateLibrary

                lib_template = TemplateLibrary.get_template(template) if isinstance(template, str) else None
                if lib_template is not None:
                    self._setup_from_library_template(lib_template)
                else:
                    self._setup_blank_template()

            self.save(force=True)
        except Exception:
            self.release_lock()
            raise

    def _setup_from_library_template(self, doc_template: Any) -> None:
        """
        Scaffolds a Scrivener-style binder tree from a `DocumentTemplate.binder_structure`
        while guaranteeing Wave A core invariants (`Manuscript`/`Draft` root folder,
        `Research` folder, and `Trash` folder).
        """
        valid_types = frozenset({"folder", "text", "character", "location", "research", "trash"})
        text_bearing_types = frozenset({"text", "character", "location", "research"})
        max_depth = 12

        def _scaffold_nodes(nodes: Any, parent_id: Optional[str], depth: int) -> None:
            if depth > max_depth or not isinstance(nodes, list):
                if depth > max_depth:
                    _logger.warning(
                        "Truncating template binder nesting beyond depth %d for template '%s'",
                        max_depth,
                        getattr(doc_template, "id", "unknown"),
                    )
                return
            for node in nodes:
                if not isinstance(node, dict):
                    _logger.warning(
                        "Skipping non-dict binder node %r in template '%s'",
                        type(node).__name__,
                        getattr(doc_template, "id", "unknown"),
                    )
                    continue
                node_title = str(node.get("title") or "Untitled").strip() or "Untitled"
                raw_type = str(node.get("type") or "text").strip().lower()
                node_type = raw_type if raw_type in valid_types else "text"

                if node_type == "trash" and self.get_trash_folder_id() is not None:
                    continue

                synopsis = str(node.get("synopsis") or "")
                item = self.add_item(
                    node_title,
                    item_type=node_type,
                    parent_id=parent_id,
                    synopsis=synopsis,
                )

                if node_type in text_bearing_types:
                    content = node.get("content")
                    if isinstance(content, str) and content.strip():
                        self.save_text(item.id, content)

                children = node.get("children")
                if isinstance(children, list) and node_type in ("folder", "trash"):
                    _scaffold_nodes(children, item.id, depth + 1)

        binder_nodes = getattr(doc_template, "binder_structure", None) or []
        _scaffold_nodes(binder_nodes, None, 0)

        # Invariant 1: Guarantee a top-level Manuscript or Draft root folder
        has_primary_root = any(
            self.items[rid].type == "folder"
            and self.items[rid].title.strip().lower() in ("manuscript", "draft")
            for rid in self.root_item_ids
            if rid in self.items
        )
        if not has_primary_root:
            loose_root_texts = [
                rid for rid in list(self.root_item_ids)
                if rid in self.items and self.items[rid].type == "text"
            ]
            primary = self.add_item("Manuscript", item_type="folder")
            # Move newly created primary folder to index 0 of root_item_ids
            if primary.id in self.root_item_ids:
                self.root_item_ids.remove(primary.id)
                self.root_item_ids.insert(0, primary.id)
            for tid in loose_root_texts:
                self.move_item(tid, primary.id)
            if not primary.children:
                fallback_md = getattr(doc_template, "markdown", "") or ""
                if isinstance(fallback_md, str) and fallback_md.strip():
                    starter = self.add_item(
                        getattr(doc_template, "name", "Main Document") or "Main Document",
                        item_type="text",
                        parent_id=primary.id,
                    )
                    self.save_text(starter.id, fallback_md)

        # Invariant 2: Guarantee a top-level Research folder
        has_research = any(
            self.items[rid].type == "folder"
            and "research" in self.items[rid].title.strip().lower()
            for rid in self.root_item_ids
            if rid in self.items
        )
        if not has_research:
            self.add_item("Research", item_type="folder")

        # Invariant 3: Guarantee a Trash folder so Wave A soft-delete invariants always hold
        if self.get_trash_folder_id() is None:
            self.add_item("Trash", item_type="trash")

    def _setup_novel_template(self):
        # 1. Manuscript Root
        manuscript = self.add_item("Manuscript", item_type="folder")
        ch1 = self.add_item("Chapter 1", item_type="folder", parent_id=manuscript.id)
        sc1 = self.add_item("Scene 1 - The Hook", item_type="text", parent_id=ch1.id,
                            synopsis="Introduce the protagonist and the inciting event.")
        self.save_text(sc1.id, "# Scene 1: The Hook\n\nThe morning sun cut through the blinds...")

        sc2 = self.add_item("Scene 2 - The Disruption", item_type="text", parent_id=ch1.id,
                            synopsis="The ordinary world changes.")
        self.save_text(sc2.id, "# Scene 2: The Disruption\n\nNothing would ever be the same...")

        # 2. Characters
        chars = self.add_item("Characters", item_type="folder")
        c1 = self.add_item("Protagonist", item_type="character", parent_id=chars.id,
                           synopsis="The hero driven by an internal wound and external goal.")
        self.save_text(c1.id, "# Protagonist Profile\n\n- **Name**: Alex Vance\n- **Goal**: Uncover the truth\n- **Flaw**: Overly distrustful")

        # 3. World & Places
        places = self.add_item("Locations & World", item_type="folder")
        p1 = self.add_item("The Archive Tower", item_type="location", parent_id=places.id)
        self.save_text(p1.id, "# The Archive Tower\n\nA monolithic glass and stone spire where forgotten records are housed.")

        # 4. Research & Notes
        self.add_item("Research & Notes", item_type="folder")
        # 5. Trash
        self.add_item("Trash", item_type="trash")

    def _setup_academic_template(self):
        manuscript = self.add_item("Paper Draft", item_type="folder")
        intro = self.add_item("1. Introduction", item_type="text", parent_id=manuscript.id,
                              synopsis="Background, problem statement, research questions.")
        self.save_text(intro.id, "# 1. Introduction\n\nUnderstanding large-scale systems requires rigorous empirical evaluation.\n\n$$\\lim_{n \\to \\infty} \\frac{1}{n} \\sum_{i=1}^n X_i = \\mu$$\n")

        lit = self.add_item("2. Related Work", item_type="text", parent_id=manuscript.id)
        self.save_text(lit.id, "# 2. Related Work\n\nPrior studies have demonstrated...")

        method = self.add_item("3. Methodology", item_type="text", parent_id=manuscript.id)
        self.save_text(method.id, "# 3. Methodology\n\nWe formalize the experimental protocol as follows:\n\n```mermaid\ngraph TD\n    A[Input Data] --> B[Preprocessing]\n    B --> C[Model Training]\n    C --> D[Evaluation]\n```\n")

        results = self.add_item("4. Results & Discussion", item_type="text", parent_id=manuscript.id)
        self.save_text(results.id, "# 4. Results & Discussion\n\nTable 1 summarizes empirical benchmarks.\n")

        conclusion = self.add_item("5. Conclusion", item_type="text", parent_id=manuscript.id)
        self.save_text(conclusion.id, "# 5. Conclusion\n\nIn this work, we presented...")

        self.add_item("Literature & BibTeX", item_type="folder")
        self.add_item("Supplementary Data", item_type="folder")
        self.add_item("Trash", item_type="trash")

    def _setup_blank_template(self):
        root = self.add_item("Draft", item_type="folder")
        doc = self.add_item("Untitled Document", item_type="text", parent_id=root.id)
        self.save_text(doc.id, "# Untitled\n\nStart writing here...")
        self.add_item("Notes", item_type="folder")
        self.add_item("Trash", item_type="trash")

    def add_item(self, title: str, item_type: str = "text", parent_id: Optional[str] = None,
                 synopsis: str = "", target_words: int = 0,
                 goal: str = "", conflict: str = "", outcome: str = "",
                 pov_character: str = "", characters_present: Optional[List[str]] = None,
                 location: str = "", items: Optional[List[str]] = None,
                 in_universe_day: int = 1, in_universe_time: str = "",
                 duration_minutes: int = 0, tension_rating: Any = 5,
                 is_unused: bool = False) -> BinderItem:
        item_id = str(uuid.uuid4())
        item = BinderItem(
            item_id=item_id,
            title=title,
            item_type=item_type,
            parent_id=parent_id,
            synopsis=synopsis,
            target_words=target_words,
            goal=goal,
            conflict=conflict,
            outcome=outcome,
            pov_character=pov_character,
            characters_present=characters_present,
            location=location,
            items=items,
            in_universe_day=in_universe_day,
            in_universe_time=in_universe_time,
            duration_minutes=duration_minutes,
            tension_rating=tension_rating,
            is_unused=is_unused
        )
        self._deleted_item_ids.discard(item_id)
        self.items[item_id] = item

        if parent_id and parent_id in self.items:
            self.items[parent_id].children.append(item_id)
        else:
            self.root_item_ids.append(item_id)

        # Always mark project dirty regardless of item_type (including folders/trash)
        self._dirty = True

        # Create empty file if text/character/location/research
        if item_type in ["text", "character", "location", "research"]:
            self.save_text(item_id, f"# {title}\n\n")

        return item

    def delete_item(self, item_id: str, permanent: bool = False):
        if item_id not in self.items:
            return

        item = self.items[item_id]
        if item.type == "trash" and not permanent:
            _logger.warning("Refusing non-permanent deletion of Trash folder '%s'", item_id)
            return

        trash_id = self.get_trash_folder_id()

        if not permanent and trash_id and not self.is_in_trash(item_id):
            # Move to trash (marks _dirty = True)
            self.move_item(item_id, trash_id)
            return

        # Permanent deletion: delete children recursively
        for child_id in list(item.children):
            self.delete_item(child_id, permanent=True)

        if item.parent_id and item.parent_id in self.items:
            if item_id in self.items[item.parent_id].children:
                self.items[item.parent_id].children.remove(item_id)
        elif item_id in self.root_item_ids:
            self.root_item_ids.remove(item_id)

        # Remove document file safely via PathSecurity
        safe_id = PathSecurity.sanitize_filename(item_id)
        doc_path = PathSecurity.safe_join(self.docs_dir, f"{safe_id}.md")
        if os.path.exists(doc_path):
            os.remove(doc_path)

        # Clean up snapshots directory for permanently deleted item
        snap_dir = PathSecurity.safe_join(self.snapshots_dir, safe_id)
        if os.path.isdir(snap_dir):
            shutil.rmtree(snap_dir, ignore_errors=True)

        self._text_hash_cache.pop(item_id, None)
        self._dirty_docs.discard(item_id)
        self._deleted_item_ids.add(item_id)
        del self.items[item_id]
        self._dirty = True

    def is_descendant(self, ancestor_id: str, candidate_id: Optional[str]) -> bool:
        """Returns True if candidate_id is equal to or a descendant of ancestor_id."""
        if not candidate_id or ancestor_id not in self.items:
            return False
        if candidate_id == ancestor_id:
            return True
        curr = self.items.get(candidate_id)
        # Guard upward parent traversal with a visited set in case a loaded binder.json contains a cycle
        visited = set()
        while curr and curr.parent_id:
            if curr.parent_id in visited:
                break
            visited.add(curr.parent_id)
            if curr.parent_id == ancestor_id:
                return True
            curr = self.items.get(curr.parent_id)
        return False

    def move_item(self, item_id: str, new_parent_id: Optional[str], index: Optional[int] = None):
        if item_id not in self.items:
            return
        # Prevent circular tree structures
        if new_parent_id and self.is_descendant(item_id, new_parent_id):
            raise ValueError(f"Cannot move item '{item_id}' into its descendant '{new_parent_id}'.")

        item = self.items[item_id]

        # Remove from old parent
        if item.parent_id and item.parent_id in self.items:
            if item_id in self.items[item.parent_id].children:
                self.items[item.parent_id].children.remove(item_id)
        elif item_id in self.root_item_ids:
            self.root_item_ids.remove(item_id)

        item.parent_id = new_parent_id
        if new_parent_id and new_parent_id in self.items:
            new_parent = self.items[new_parent_id]
            if index is not None and 0 <= index <= len(new_parent.children):
                new_parent.children.insert(index, item_id)
            else:
                new_parent.children.append(item_id)
        else:
            if index is not None and 0 <= index <= len(self.root_item_ids):
                self.root_item_ids.insert(index, item_id)
            else:
                self.root_item_ids.append(item_id)

        item.updated_at = time.time()
        self._dirty = True

    def get_trash_folder_id(self) -> Optional[str]:
        for item_id, item in self.items.items():
            if item.type == "trash":
                return item_id
        return None

    def split_item(self, item_id: str, split_index: int, new_title: str = "New Scene") -> Tuple[BinderItem, BinderItem]:
        """
        Splits text item at split_index into two consecutive sibling items.
        Part 1 remains in the original item; Part 2 is saved into a new item.
        Rejects negative split indices and structural container items (folder/trash).
        """
        if item_id not in self.items:
            raise KeyError(f"Item not found: {item_id}")
        orig_item = self.items[item_id]
        if orig_item.type in ("folder", "trash"):
            raise ValueError(f"Cannot split non-text container item '{item_id}' of type '{orig_item.type}'")
        if isinstance(split_index, bool) or not isinstance(split_index, int) or split_index < 0:
            raise ValueError(f"split_index must be a non-negative integer, got {split_index!r}")

        full_text = self.get_text(item_id)

        part1 = full_text[:split_index].rstrip()
        part2 = full_text[split_index:].lstrip()

        parent_id = orig_item.parent_id
        sibling_idx = None
        if parent_id and parent_id in self.items:
            children = self.items[parent_id].children
            if item_id in children:
                sibling_idx = children.index(item_id) + 1
        elif item_id in self.root_item_ids:
            sibling_idx = self.root_item_ids.index(item_id) + 1

        # Create and persist part 2 first so orig_item is never truncated if creation fails
        new_item = self.add_item(
            title=new_title,
            item_type=orig_item.type,
            parent_id=parent_id
        )
        if sibling_idx is not None:
            self.move_item(new_item.id, parent_id, index=sibling_idx)

        new_item.pov_character = orig_item.pov_character
        new_item.characters_present = list(orig_item.characters_present)
        new_item.location = orig_item.location
        new_item.items = list(orig_item.items)
        new_item.label = orig_item.label
        new_item.in_universe_day = orig_item.in_universe_day
        new_item.in_universe_time = orig_item.in_universe_time
        new_item.status = orig_item.status
        new_item.author = orig_item.author
        new_item.last_edited_by = orig_item.last_edited_by
        if hasattr(orig_item, "custom_metadata") and isinstance(orig_item.custom_metadata, dict):
            new_item.custom_metadata = dict(orig_item.custom_metadata)
        self.save_text(new_item.id, part2)

        self.save_text(item_id, part1)
        orig_item.updated_at = time.time()

        self._dirty = True
        return orig_item, new_item

    def merge_items(self, item_ids: List[str], merged_title: Optional[str] = None,
                    divider: str = "\n\n***\n\n") -> BinderItem:
        """
        Merges multiple sibling items into a single combined item.
        Deduplicates item IDs preserving order so duplicate IDs never delete the primary item.
        The first item is retained and updated with concatenated text; subsequent items are removed.
        """
        dedup_ids = list(dict.fromkeys(item_ids or []))
        if len(dedup_ids) < 2:
            raise ValueError("Merging requires at least two distinct item IDs")

        valid_items = [self.items[iid] for iid in dedup_ids if iid in self.items]
        if len(valid_items) < 2:
            raise ValueError("Not enough valid distinct items to merge")

        primary_item = valid_items[0]
        texts = [self.get_text(it.id).strip() for it in valid_items]
        merged_text = divider.join(texts)

        if merged_title:
            primary_item.title = merged_title

        self.save_text(primary_item.id, merged_text)
        primary_item.updated_at = time.time()

        for other in valid_items[1:]:
            if other.id == primary_item.id or other.id not in self.items:
                continue
            # Guard ancestor-descendant merge (e.g. merge_items([child, parent])):
            # lift primary_item out of `other`'s subtree BEFORE permanently deleting `other`
            if self.is_descendant(other.id, primary_item.id):
                safe_ancestor = other.parent_id
                while safe_ancestor and (
                    safe_ancestor == other.id
                    or self.is_descendant(primary_item.id, safe_ancestor)
                ):
                    safe_ancestor = self.items[safe_ancestor].parent_id if safe_ancestor in self.items else None
                self.move_item(primary_item.id, safe_ancestor)
            # Preserve any remaining nested children by re-parenting them before removing secondary item
            target_parent = primary_item.parent_id
            for child_id in list(other.children):
                if child_id in self.items and child_id != primary_item.id:
                    dest_p = target_parent
                    if dest_p and self.is_descendant(child_id, dest_p):
                        dest_p = None
                    self.move_item(child_id, dest_p)
            self.delete_item(other.id, permanent=True)

        self._dirty = True
        return primary_item

    def get_text(self, item_id: str, *, update_cache: bool = True) -> str:
        safe_id = PathSecurity.sanitize_filename(item_id)
        doc_path = PathSecurity.safe_join(self.docs_dir, f"{safe_id}.md")
        if os.path.exists(doc_path):
            try:
                with open(doc_path, "r", encoding="utf-8", newline="") as f:
                    content = f.read()
                if update_cache:
                    self._text_hash_cache[item_id] = hashlib.sha256(content.encode("utf-8")).hexdigest()
                return content
            except UnicodeDecodeError as exc:
                # Log decode error without clearing or overwriting _text_hash_cache
                log_suppressed(_logger, f"UTF-8 decode error reading '{item_id}' from {doc_path}", exc)
                try:
                    with open(doc_path, "r", encoding="utf-8", errors="replace", newline="") as f:
                        return f.read()
                except OSError as io_exc:
                    log_suppressed(_logger, f"Fallback read failed for '{item_id}' from {doc_path}", io_exc)
                    return ""
            except Exception as exc:
                log_suppressed(_logger, f"I/O error reading '{item_id}' from {doc_path}", exc)
                return ""
        return ""

    def save_text(
        self,
        item_id: str,
        text: str,
        author: Optional[str] = None,
        *,
        raise_on_conflict: bool = False,
    ):
        if item_id in self._deleted_item_ids:
            raise ValueError(f"Refusing to save text for permanently deleted item '{item_id}'")
        if item_id not in self.items:
            raise ValueError(f"Item '{item_id}' not found in project binder")

        os.makedirs(self.docs_dir, exist_ok=True)
        safe_id = PathSecurity.sanitize_filename(item_id)
        doc_path = PathSecurity.safe_join(self.docs_dir, f"{safe_id}.md")

        # Skip redundant atomic writes + fsyncs during autosave when content hash matches on-disk file
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        expected_hash = self._text_hash_cache.get(item_id)
        if os.path.exists(doc_path):
            try:
                with open(doc_path, "r", encoding="utf-8", errors="replace", newline="") as fh:
                    disk_text = fh.read()
                disk_hash = hashlib.sha256(disk_text.encode("utf-8")).hexdigest()
            except OSError:
                disk_text = None
                disk_hash = None

            if expected_hash == h and disk_hash == h:
                return

            # External-edit conflict guard: if disk changed outside this session, NEVER silently clobber!
            if expected_hash is not None and disk_hash is not None and disk_hash != expected_hash and disk_hash != h:
                backup_dir = PathSecurity.safe_join(self.snapshots_dir, safe_id)
                os.makedirs(backup_dir, exist_ok=True)
                base_ts = int(time.time() * 1000)
                conflict_id = f"external_conflict_{base_ts}"
                suffix = 0
                while os.path.exists(PathSecurity.safe_join(backup_dir, f"{conflict_id}.json")):
                    suffix += 1
                    conflict_id = f"external_conflict_{base_ts}_{suffix}"
                backup_path = PathSecurity.safe_join(backup_dir, f"{conflict_id}.txt")
                atomic_write(backup_path, disk_text or "")
                conflict_meta = {
                    "id": conflict_id,
                    "item_id": item_id,
                    "note": "External disk version preserved automatically before overwrite",
                    "author": "External Editor",
                    "timestamp": time.time(),
                    "date_str": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "words": len((disk_text or "").split()),
                    "hash": disk_hash,
                    "disk_sha256": disk_hash,
                    "expected_sha256": expected_hash,
                    "backup_path": backup_path,
                }
                atomic_write(
                    PathSecurity.safe_join(backup_dir, f"{conflict_id}.json"),
                    json.dumps(conflict_meta, indent=2),
                )
                self.last_conflicts.append(conflict_meta)
                if raise_on_conflict:
                    raise ExternalEditConflictError(
                        item_id=item_id,
                        disk_hash=disk_hash,
                        expected_hash=expected_hash,
                        backup_path=backup_path,
                    )

        atomic_write(doc_path, text)
        item = self.items.get(item_id)
        if item is not None:
            resolved_author = (author or "").strip() or item.last_edited_by or self.author or "Author"
            if not item.author:
                item.author = resolved_author
            item.last_edited_by = resolved_author
        self._text_hash_cache[item_id] = h
        if item_id in self.items:
            self.items[item_id].updated_at = time.time()
            self._dirty = True

    def get_word_count(self, item_id: str) -> int:
        text = self.get_text(item_id, update_cache=False)
        return len(text.split())

    def get_composite_text(self, item_ids: List[str], include_unused: bool = False) -> str:
        """Concatenates texts of multiple binder items (Scrivenings composite view)."""
        chunks = []
        for i_id in item_ids:
            if i_id in self.items and self.items[i_id].type != "folder":
                if not include_unused and getattr(self.items[i_id], "is_unused", False):
                    continue
                text = self.get_text(i_id, update_cache=False).strip()
                if text:
                    chunks.append(text)
        return "\n\n---\n\n".join(chunks)

    def get_scrivenings_composite(self, item_ids: List[str], include_unused: bool = False) -> str:
        """Generates a composite text buffer with resilient boundary markers."""
        from ..scrivener.scrivenings import ScriveningsEngine
        items_data = []
        for i_id in item_ids:
            if i_id in self.items and self.items[i_id].type != "folder":
                if not include_unused and getattr(self.items[i_id], "is_unused", False):
                    continue
                title = self.items[i_id].title
                content = self.get_text(i_id, update_cache=False)
                items_data.append((i_id, title, content))
        return ScriveningsEngine.compose(items_data)

    def save_scrivenings_composite(self, composite_text: str) -> Dict[str, Any]:
        """Decomposes composite text and updates individual document files."""
        from ..scrivener.scrivenings import ScriveningsEngine
        decomp = ScriveningsEngine.decompose(composite_text)
        updated_count = 0
        for i_id, content in decomp["scenes"].items():
            if i_id in self.items:
                self.save_text(i_id, content)
                updated_count += 1
        return {
            "updated_count": updated_count,
            "unattributed": decomp.get("unattributed", []),
            "success": decomp.get("success", True)
        }

    def get_all_descendant_ids(self, parent_id: str, _visited: Optional[set] = None) -> List[str]:
        """Gets all descendants of a binder item in depth-first order (cycle-safe)."""
        res: List[str] = []
        if parent_id not in self.items:
            return res
        visited = _visited if _visited is not None else {parent_id}
        for child_id in self.items[parent_id].children:
            if child_id in visited or child_id not in self.items:
                continue
            visited.add(child_id)
            res.append(child_id)
            res.extend(self.get_all_descendant_ids(child_id, _visited=visited))
        return res

    def is_in_trash(self, item_id: str) -> bool:
        """Returns True if item_id is the Trash folder or any descendant inside Trash."""
        trash_id = self.get_trash_folder_id()
        if not trash_id:
            return False
        return self.is_descendant(trash_id, item_id)

    def get_manuscript_total_words(self, include_unused: bool = False) -> int:
        """
        Computes total manuscript word count, excluding Trash descendants,
        non-manuscript entities (character, location, research), folders, and unused scenes.
        """
        trash_id = self.get_trash_folder_id()
        total = 0
        for item_id, item in self.items.items():
            if item.type in self.NON_MANUSCRIPT_TYPES:
                continue
            if trash_id and self.is_descendant(trash_id, item_id):
                continue
            if not include_unused and getattr(item, "is_unused", False):
                continue
            total += self.get_word_count(item_id)
        return total

    # Alias for callers using get_total_word_count()
    get_total_word_count = get_manuscript_total_words

    # --- Snapshots System ---
    @staticmethod
    def _snapshot_sort_key(meta: Dict[str, Any], fallback_name: str = "") -> Tuple[float, int, int, str]:
        try:
            ts = float(meta.get("timestamp", 0.0))
        except (TypeError, ValueError):
            ts = 0.0
        sid = str(meta.get("id", "") or fallback_name)
        ms_val = 0
        seq_val = 0
        parts = sid.rsplit("_", 2)
        if len(parts) >= 2 and parts[-1].isdigit():
            if len(parts) == 3 and parts[-2].isdigit():
                ms_val = int(parts[-2])
                seq_val = int(parts[-1])
            else:
                ms_val = int(parts[-1])
        return (ts, ms_val, seq_val, sid)

    def take_snapshot(
        self,
        item_id: str,
        note: str = "",
        author: Optional[str] = None,
        *,
        protect_snapshot_ids: Optional[set] = None,
    ) -> str:
        """Captures an atomic snapshot version of the document with content deduplication and author attribution."""
        if item_id not in self.items:
            raise ValueError(f"Item {item_id} not found")
        safe_id = PathSecurity.sanitize_filename(item_id)
        item_dir = PathSecurity.safe_join(self.snapshots_dir, safe_id)
        os.makedirs(item_dir, exist_ok=True)

        content = self.get_text(item_id, update_cache=False)
        h = hashlib.sha256(content.encode("utf-8")).hexdigest()

        # Check latest regular snap_* snapshot to prevent redundant duplicates
        snaps = self.list_snapshots(item_id)
        regular_snaps = [s for s in snaps if str(s.get("id", "")).startswith("snap_")]
        if regular_snaps:
            latest = regular_snaps[0]
            latest_id = latest.get("id", "")
            latest_text = self.get_snapshot_text(item_id, latest_id)
            if latest_text is not None and hashlib.sha256(latest_text.encode("utf-8")).hexdigest() == h:
                return latest_id

        # Millisecond timestamp with collision counter ensures unique IDs even during rapid scripted saves
        base_ts = int(time.time() * 1000)
        snapshot_id = f"snap_{base_ts}"
        suffix = 0
        while os.path.exists(PathSecurity.safe_join(item_dir, f"{snapshot_id}.json")):
            suffix += 1
            snapshot_id = f"snap_{base_ts}_{suffix}"

        item = self.items.get(item_id)
        resolved_author = (
            (author or "").strip()
            or (item.last_edited_by if item else "")
            or (item.author if item else "")
            or self.author
            or "Author"
        )
        snap_meta = {
            "id": snapshot_id,
            "timestamp": time.time(),
            "date_str": time.strftime("%Y-%m-%d %H:%M:%S"),
            "author": resolved_author,
            "note": note,
            "words": len(content.split()),
            "hash": h
        }

        atomic_write(PathSecurity.safe_join(item_dir, f"{snapshot_id}.txt"), content)
        atomic_write(PathSecurity.safe_join(item_dir, f"{snapshot_id}.json"), json.dumps(snap_meta, indent=2))
        self.prune_snapshots(item_id, max_keep=30, protect_ids=protect_snapshot_ids)

        return snapshot_id

    def prune_snapshots(
        self,
        item_id: str,
        max_keep: int = 30,
        *,
        protect_ids: Optional[set] = None,
    ) -> int:
        """
        Prunes older regular `snap_*` snapshots exceeding `max_keep` retention threshold.
        NEVER deletes `external_conflict_*` backups or explicitly protected snapshot IDs.
        """
        snaps = self.list_snapshots(item_id)
        regular_snaps = [
            s for s in snaps
            if str(s.get("id", "")).startswith("snap_")
            and not str(s.get("id", "")).startswith("external_conflict_")
        ]
        if len(regular_snaps) <= max_keep:
            return 0
        safe_id = PathSecurity.sanitize_filename(item_id)
        item_dir = PathSecurity.safe_join(self.snapshots_dir, safe_id)
        protected = set(protect_ids or ())
        to_delete = regular_snaps[max_keep:]
        removed = 0
        for s in to_delete:
            sid = s.get("id")
            if sid and sid not in protected:
                safe_sid = PathSecurity.sanitize_filename(sid)
                txt_p = PathSecurity.safe_join(item_dir, f"{safe_sid}.txt")
                json_p = PathSecurity.safe_join(item_dir, f"{safe_sid}.json")
                if os.path.exists(txt_p):
                    os.remove(txt_p)
                if os.path.exists(json_p):
                    os.remove(json_p)
                removed += 1
        return removed

    def list_snapshots(self, item_id: str) -> List[Dict[str, Any]]:
        safe_id = PathSecurity.sanitize_filename(item_id)
        item_dir = PathSecurity.safe_join(self.snapshots_dir, safe_id)
        if not os.path.exists(item_dir):
            return []
        entries: List[Tuple[Tuple[float, int, int, str], Dict[str, Any]]] = []
        for fname in os.listdir(item_dir):
            if fname.endswith(".json"):
                try:
                    with open(os.path.join(item_dir, fname), "r", encoding="utf-8") as f:
                        meta = json.load(f)
                        if isinstance(meta, dict):
                            meta.setdefault("author", self.author or "Author")
                            entries.append((self._snapshot_sort_key(meta, fname[:-5]), meta))
                except Exception as exc:
                    log_suppressed(_logger, f"Skipping corrupt snapshot metadata {fname}", exc)
        entries.sort(key=lambda pair: pair[0], reverse=True)
        return [meta for _, meta in entries]

    def get_snapshot_text(self, item_id: str, snapshot_id: str) -> str:
        safe_id = PathSecurity.sanitize_filename(item_id)
        safe_snap = PathSecurity.sanitize_filename(snapshot_id)
        snap_file = PathSecurity.safe_join(self.snapshots_dir, safe_id, f"{safe_snap}.txt")
        if os.path.exists(snap_file):
            with open(snap_file, "r", encoding="utf-8", newline="") as f:
                return f.read()
        return ""

    def restore_snapshot(self, item_id: str, snapshot_id: str, author: Optional[str] = None) -> bool:
        """
        Safely restores a snapshot. Verifies the snapshot file and metadata JSON exist
        and match their recorded SHA-256 hash (`hash` or `disk_sha256`). Returns False
        WITHOUT modifying the live document if the snapshot is missing or corrupt.
        """
        if item_id not in self.items or not snapshot_id:
            return False

        safe_id = PathSecurity.sanitize_filename(item_id)
        safe_snap = PathSecurity.sanitize_filename(snapshot_id)
        item_dir = PathSecurity.safe_join(self.snapshots_dir, safe_id)
        snap_txt = PathSecurity.safe_join(item_dir, f"{safe_snap}.txt")
        snap_json = PathSecurity.safe_join(item_dir, f"{safe_snap}.json")

        if not os.path.isfile(snap_txt) or not os.path.isfile(snap_json):
            return False

        try:
            with open(snap_txt, "r", encoding="utf-8", newline="") as f:
                text = f.read()
        except OSError:
            return False

        # Verify integrity against metadata JSON (supports both regular `hash` and conflict `disk_sha256`)
        try:
            with open(snap_json, "r", encoding="utf-8") as mf:
                meta = json.load(mf)
            if not isinstance(meta, dict):
                return False
            expected_hash = meta.get("hash") or meta.get("disk_sha256")
            if not expected_hash:
                return False
            actual_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if actual_hash != expected_hash:
                return False
        except Exception:
            # Corrupt snapshot metadata -> refuse to overwrite live document
            return False

        # Snapshot current live text first while protecting the target snapshot from pruning
        self.take_snapshot(
            item_id,
            note="Auto-snapshot before restore",
            author=author,
            protect_snapshot_ids={snapshot_id},
        )
        self.save_text(item_id, text, author=author)
        return True

    def verify_and_repair_integrity(self) -> Dict[str, Any]:
        """Scans project items and docs for anomalies and safely repairs them without duplicating orphans."""
        repaired_cycles = 0
        repaired_dangling = 0
        orphans_recovered = 0

        # 1. Break circular parent references and detach from old parent's .children
        for i_id, item in list(self.items.items()):
            if item.parent_id and item.parent_id not in self.items:
                item.parent_id = None
                if i_id not in self.root_item_ids:
                    self.root_item_ids.append(i_id)
                repaired_dangling += 1
                self._dirty = True
                continue

            curr = item.parent_id
            chain = {i_id}
            while curr and curr in self.items:
                if curr in chain:
                    old_parent = item.parent_id
                    if old_parent and old_parent in self.items and i_id in self.items[old_parent].children:
                        self.items[old_parent].children.remove(i_id)
                    item.parent_id = None
                    if i_id not in self.root_item_ids:
                        self.root_item_ids.append(i_id)
                    repaired_cycles += 1
                    self._dirty = True
                    break
                chain.add(curr)
                curr = self.items[curr].parent_id

        # 2. Repair dangling, duplicate, self-referential, or mismatched child IDs (prevents .children cycles)
        for i_id, item in self.items.items():
            seen_children = set()
            valid_children = []
            for c in item.children:
                if c not in self.items:
                    repaired_dangling += 1
                    self._dirty = True
                    continue
                if c == i_id or c in seen_children:
                    repaired_cycles += 1
                    self._dirty = True
                    continue
                if self.items[c].parent_id != i_id:
                    # Child was detached to root or belongs to another parent -> drop stale edge
                    repaired_cycles += 1
                    self._dirty = True
                    continue
                seen_children.add(c)
                valid_children.append(c)
            if valid_children != item.children:
                item.children = valid_children
                self._dirty = True

        # 3. Clean & deduplicate root item IDs, stripping items with valid parents & attaching invisible roots
        valid_roots = list(
            dict.fromkeys(
                r for r in self.root_item_ids
                if r in self.items and not (self.items[r].parent_id and self.items[r].parent_id in self.items)
            )
        )
        for i_id, item in self.items.items():
            if item.parent_id is None and i_id not in valid_roots:
                valid_roots.append(i_id)
        if valid_roots != self.root_item_ids:
            repaired_dangling += abs(len(self.root_item_ids) - len(valid_roots))
            self.root_item_ids = valid_roots
            self._dirty = True

        # 4. Re-register orphaned <doc_id>.md files under their REAL doc_id with REAL content intact
        if os.path.exists(self.docs_dir):
            for fname in sorted(os.listdir(self.docs_dir)):
                if fname.endswith(".md"):
                    doc_id = fname[:-3]
                    if doc_id and doc_id not in self.items:
                        safe_id = PathSecurity.sanitize_filename(doc_id)
                        doc_path = PathSecurity.safe_join(self.docs_dir, fname)
                        title = f"Recovered {doc_id[:8]}"
                        try:
                            with open(doc_path, "r", encoding="utf-8", errors="replace") as f:
                                raw_content = f.read()
                            for line in raw_content.splitlines():
                                s = line.strip()
                                if s.startswith("#"):
                                    heading = s.lstrip("#").strip()
                                    if heading:
                                        title = heading
                                        break
                        except OSError:
                            raw_content = ""

                        # Register directly under the real doc_id without overwriting docs/<doc_id>.md
                        recovered_item = BinderItem(
                            item_id=doc_id,
                            title=title,
                            item_type="text",
                            parent_id=None,
                            synopsis="Recovered orphaned document from disk."
                        )
                        self._deleted_item_ids.discard(doc_id)
                        self.items[doc_id] = recovered_item
                        if doc_id not in self.root_item_ids:
                            self.root_item_ids.append(doc_id)
                        if raw_content:
                            self._text_hash_cache[doc_id] = hashlib.sha256(
                                raw_content.encode("utf-8")
                            ).hexdigest()
                        orphans_recovered += 1
                        self._dirty = True

        if self._dirty:
            self.save(force=True)

        return {
            "healthy": (repaired_cycles == 0 and repaired_dangling == 0 and orphans_recovered == 0),
            "repaired_cycles": repaired_cycles,
            "repaired_dangling": repaired_dangling,
            "orphans_recovered": orphans_recovered
        }

    # --- Persistence ---
    def save(self, force: bool = False):
        """Saves project metadata and binder structure to disk atomically."""
        if not force and not self._dirty and os.path.exists(self.meta_file):
            return

        os.makedirs(self.root_dir, exist_ok=True)
        meta = {
            "title": self.title,
            "author": self.author,
            "target_word_count": self.target_word_count,
            "created_at": self.created_at,
            "updated_at": time.time()
        }
        atomic_write(self.meta_file, json.dumps(meta, indent=2))

        binder_data = {
            "root_item_ids": self.root_item_ids,
            "items": {k: v.to_dict() for k, v in self.items.items()}
        }
        atomic_write(self.binder_file, json.dumps(binder_data, indent=2))
        self._dirty = False

    def load(self, *, acquire_lock: bool = False, force_lock: bool = False):
        """Loads project from directory (recovering any unfinished WAL journal and optionally acquiring lock)."""
        if acquire_lock:
            self.acquire_lock(force=force_lock)
        try:
            # Automatically roll back any unfinished WAL transaction left by a prior crash
            wal_file = os.path.join(self.root_dir, WAL_JOURNAL_FILENAME)
            if os.path.isfile(wal_file):
                recover_project_wal(self.root_dir)

            self._text_hash_cache.clear()
            self._dirty_docs.clear()
            self.last_conflicts.clear()
            self.items = {}
            self.root_item_ids = []

            if os.path.exists(self.meta_file):
                with open(self.meta_file, "r", encoding="utf-8-sig") as f:
                    meta = json.load(f)
                    if not isinstance(meta, dict):
                        raise ValueError("project.json root must be a JSON object.")
                    self.title = meta.get("title", "Untitled Project")
                    self.author = meta.get("author", "Author")
                    self.target_word_count = meta.get("target_word_count", 50000)
                    self.created_at = meta.get("created_at", time.time())

            if os.path.exists(self.binder_file):
                with open(self.binder_file, "r", encoding="utf-8-sig") as f:
                    binder_data = json.load(f)
                    if not isinstance(binder_data, dict):
                        raise ValueError("binder.json root must be a JSON object.")
                    self.root_item_ids = list(binder_data.get("root_item_ids", []))
                    loaded_items: Dict[str, BinderItem] = {}
                    for k, v in (binder_data.get("items") or {}).items():
                        if isinstance(v, dict):
                            item = BinderItem.from_dict(v)
                            item.id = k
                            loaded_items[k] = item
                    self.items = loaded_items
            self._deleted_item_ids.clear()
            self._dirty = False
        except Exception:
            if acquire_lock:
                self.release_lock()
            raise
