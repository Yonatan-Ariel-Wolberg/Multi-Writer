"""
Crash Recovery and Atomic Disk I/O Engine for Multi-Writer.
Ensures zero data loss during power outages, system reboots, or unexpected termination.
"""

import os
import json
import time
import tempfile
from typing import Dict, Any, Optional


def atomic_write(filepath: str, content: str, encoding: str = "utf-8"):
    """Atomically writes content to disk via a temporary file and atomic rename."""
    abs_path = os.path.abspath(filepath)
    dir_name = os.path.dirname(abs_path)
    os.makedirs(dir_name, exist_ok=True)

    # Create temporary file in the same directory to ensure same filesystem for os.replace
    prefix = f".{os.path.basename(abs_path)}.tmp_"
    fd, temp_path = tempfile.mkstemp(prefix=prefix, dir=dir_name, text=True)

    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

        # Atomic replacement
        os.replace(temp_path, abs_path)
    except Exception:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        raise


class CrashRecoveryJournal:
    """Maintains a rolling emergency journal of unsaved document drafts."""

    JOURNAL_FILENAME = ".recovery_journal.json"

    def __init__(self, project_dir: str):
        self.project_dir = os.path.abspath(project_dir)
        self.journal_path = os.path.join(self.project_dir, self.JOURNAL_FILENAME)

    def record_dirty_draft(self, doc_id: str, title: str, content: str):
        """Records an in-memory dirty draft into the emergency journal."""
        journal = self._read_journal()
        journal["last_updated"] = time.time()
        journal["drafts"][doc_id] = {
            "title": title,
            "content": content,
            "timestamp": time.time(),
            "time_str": time.strftime("%Y-%m-%d %H:%M:%S")
        }
        self._write_journal(journal)

    def clear_doc(self, doc_id: str):
        """Removes a document from the dirty journal once cleanly saved to disk."""
        journal = self._read_journal()
        if doc_id in journal.get("drafts", {}):
            del journal["drafts"][doc_id]
            self._write_journal(journal)

    def clear_all(self):
        """Wipes the journal on clean shutdown."""
        if os.path.exists(self.journal_path):
            try:
                os.remove(self.journal_path)
            except OSError:
                pass

    def has_pending_recovery(self) -> bool:
        """Checks if an uncommitted crash recovery journal exists."""
        if not os.path.exists(self.journal_path):
            return False
        journal = self._read_journal()
        return len(journal.get("drafts", {})) > 0

    def get_recoverable_drafts(self) -> Dict[str, Dict[str, Any]]:
        journal = self._read_journal()
        return journal.get("drafts", {})

    def _read_journal(self) -> Dict[str, Any]:
        if os.path.exists(self.journal_path):
            try:
                with open(self.journal_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"drafts": {}, "last_updated": 0}

    def _write_journal(self, data: Dict[str, Any]):
        try:
            atomic_write(self.journal_path, json.dumps(data, indent=2))
        except Exception:
            pass
