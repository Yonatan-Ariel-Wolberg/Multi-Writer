"""
Multi-Writer — Local-First Visual Git Collaboration Panel
======================================================================
Module:       multi_writer.ui.git_collab_panel
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (subprocess, os, re, html, difflib, dataclasses);
              multi_writer.core.{logging_utils, security, i18n};
              multi_writer.ui.{headless_qt, qt_compat, theme, accessibility}

Purpose:
    Provides a 100% offline, strictly local visual Git collaboration engine
    (`LocalGitService`) and Qt panel (`GitCollabPanel`) for manuscript version
    control inside Multi-Writer:
      - `LocalGitService`: pure-stdlib `subprocess` wrapper supporting ONLY
        strictly local Git commands (`init`, `status`, `diff`, `stage`,
        `unstage`, `commit`, `log`, `branches`, `create_branch`,
        `checkout_branch`, `revert_file`). Never auto-pushes or contacts
        remotes!
      - Hardened against flag injection (`-rf`, `--exec=...`) and symlink /
        path traversal escapes: validates every file path strictly inside
        `repo_root` via `os.path.realpath`, rejects any leading `-` flag-like
        path component or branch name, uses `shell=False`, and always passes
        `--` before path arguments.
      - `GitCollabPanel(QWidget)`: clean visual UI featuring a branch bar with
        branch selector + `+ Branch`, modified/untracked file list with
        Stage/Unstage checkboxes, color-coded unified diff preview, commit
        message input + `Commit Locally`, and a recent local commit history
        table — fully themed across Light, Dark, and Book Sepia via
        `apply_theme(theme_name)`.

Key Invariants & Design Notes:
    - Runs identically under real PySide6/PyQt6 and headless CI stub mode.
    - Zero silent `except ...: pass` handlers anywhere in this module.
"""

from __future__ import annotations

import difflib
import html
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from ..core.i18n import t
from ..core.logging_utils import get_logger, log_suppressed
from ..core.security import PathSecurity, SecurityError
from .accessibility import apply_accessibility_metadata
from .headless_qt import (
    QT_AVAILABLE,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
    Qt,
    _BaseHeadlessWidget,
)
from .qt_compat import QtWidgets, Signal
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.git_collab_panel")

# Real Qt QTableWidget or clean headless fallback (avoids editing headless_qt.py)
if QT_AVAILABLE and QtWidgets is not None:
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
else:
    class QTableWidgetItem:
        """Minimal headless stand-in for `QTableWidgetItem`."""

        def __init__(self, text: str = "") -> None:
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setText(self, text: str) -> None:
            self._text = str(text)

    class QTableWidget(_BaseHeadlessWidget):
        """Minimal headless stand-in for `QTableWidget`."""

        def __init__(self, rows: int = 0, cols: int = 0, parent: Any = None) -> None:
            super().__init__(parent)
            self._row_count: int = int(rows)
            self._col_count: int = int(cols)
            self._headers: List[str] = []
            self._cells: Dict[tuple, QTableWidgetItem] = {}

        def setColumnCount(self, cols: int) -> None:
            self._col_count = int(cols)

        def columnCount(self) -> int:
            return self._col_count

        def setRowCount(self, rows: int) -> None:
            self._row_count = int(rows)

        def rowCount(self) -> int:
            return self._row_count

        def setHorizontalHeaderLabels(self, labels: Sequence[str]) -> None:
            self._headers = [str(lbl) for lbl in labels]

        def horizontalHeaderLabels(self) -> List[str]:
            return list(self._headers)

        def setItem(self, row: int, col: int, item: QTableWidgetItem) -> None:
            self._cells[(int(row), int(col))] = item

        def item(self, row: int, col: int) -> Optional[QTableWidgetItem]:
            return self._cells.get((int(row), int(col)))

        def clearContents(self) -> None:
            self._cells.clear()

        def setEditTriggers(self, *_args: Any) -> None:
            return None

        def setSelectionBehavior(self, *_args: Any) -> None:
            return None

        def setAlternatingRowColors(self, *_args: Any) -> None:
            return None


# Strictly local Git subcommands allowed by LocalGitService (ZERO network commands)
_ALLOWED_LOCAL_SUBCOMMANDS = frozenset({
    "init",
    "status",
    "diff",
    "add",
    "reset",
    "rm",
    "commit",
    "log",
    "branch",
    "checkout",
    "restore",
    "rev-parse",
    "symbolic-ref",
    "config",
    "ls-files",
})

_FORBIDDEN_REMOTE_SUBCOMMANDS = frozenset({
    "push",
    "pull",
    "fetch",
    "clone",
    "ls-remote",
    "remote",
    "submodule",
    "send-email",
})

_BRANCH_FORBIDDEN_RE = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]|(\.\.)|(@\{)|(//)")

# Mandatory config-override flags defeating passive .git/config RCE
# (core.fsmonitor, diff.external, credential.helper) on every Git subprocess invocation.
SAFE_GIT_CONFIG_ARGS: tuple = (
    "-c", "core.fsmonitor=false",
    "-c", "diff.external=",
    "-c", "credential.helper=",
)


class GitCommandError(RuntimeError):
    """Raised when a strictly local Git subprocess exits with an error."""


class GitSecurityError(SecurityError, ValueError):
    """Raised when a Git path, branch name, or command violates local containment or flag-injection guards."""


@dataclass(frozen=True)
class GitFileStatus:
    """Normalized local Git working-tree/index status for a single repository file."""

    path: str
    index_status: str
    worktree_status: str
    staged: bool
    unstaged: bool
    untracked: bool

    @property
    def status_code(self) -> str:
        return f"{self.index_status}{self.worktree_status}"

    @property
    def label(self) -> str:
        if self.untracked:
            return "Untracked"
        parts: List[str] = []
        if self.staged:
            parts.append(f"Staged ({self.index_status})")
        if self.unstaged:
            parts.append(f"Modified ({self.worktree_status})")
        return " / ".join(parts) or "Clean"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "index_status": self.index_status,
            "worktree_status": self.worktree_status,
            "staged": self.staged,
            "unstaged": self.unstaged,
            "untracked": self.untracked,
            "status_code": self.status_code,
            "label": self.label,
        }


@dataclass(frozen=True)
class GitCommitInfo:
    """Metadata record for a local Git commit."""

    commit_hash: str
    short_hash: str
    author: str
    date: str
    message: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "commit_hash": self.commit_hash,
            "short_hash": self.short_hash,
            "author": self.author,
            "date": self.date,
            "message": self.message,
        }


# ---------------------------------------------------------------------------
# Pure-Python Stdlib Local Git Service
# ---------------------------------------------------------------------------


class LocalGitService:
    """Strictly local, flag-injection-hardened Git subprocess service (zero auto-push/remote calls)."""

    DEFAULT_AUTHOR_NAME: str = "Multi-Writer Author"
    DEFAULT_AUTHOR_EMAIL: str = "author@multiwriter.local"

    def __init__(self, repo_root: str) -> None:
        if not repo_root or not str(repo_root).strip():
            raise ValueError("Repository root path cannot be empty.")
        self.repo_root: str = os.path.realpath(os.path.abspath(str(repo_root)))

    # ---- Security & Validation Guards ----

    def _validate_repo_path(self, path: str) -> str:
        """Validate `path` against flag injection (`-rf`) and enforce strict containment in `repo_root`."""
        if not isinstance(path, str) or not path.strip():
            raise GitSecurityError("Git file path must be a non-empty string.")
        if "\x00" in path or "\r" in path or "\n" in path:
            raise GitSecurityError("Control character or NUL byte detected in Git file path.")

        raw_norm = path.strip().replace("\\", "/")
        if raw_norm.startswith("-"):
            raise GitSecurityError(f"Flag-injection filename rejected: {path!r}")

        # Reject any raw segment starting with '-' before path resolution too
        raw_segments = [seg for seg in raw_norm.split("/") if seg and seg != "."]
        if not raw_segments:
            raise GitSecurityError(f"Invalid repository path: {path!r}")
        for seg in raw_segments:
            if seg == "..":
                raise GitSecurityError(f"Parent traversal rejected in Git path: {path!r}")
            if seg == ".git":
                raise GitSecurityError(f"Direct .git metadata modification is forbidden: {path!r}")
            if seg.startswith("-"):
                raise GitSecurityError(f"Flag-like path component rejected: {path!r}")

        if os.path.isabs(path):
            real_target = os.path.realpath(path)
            try:
                common = os.path.commonpath([self.repo_root, real_target])
            except ValueError as exc:
                raise GitSecurityError(f"Cross-drive Git path rejected: {path!r}") from exc
            if common != self.repo_root:
                raise GitSecurityError(f"Git path escapes repository root: {path!r}")
        else:
            try:
                real_target = PathSecurity.safe_join(self.repo_root, path)
            except SecurityError as exc:
                raise GitSecurityError(str(exc)) from exc

        rel = os.path.relpath(real_target, self.repo_root).replace(os.sep, "/")
        if rel in ("", ".") or rel.startswith("../") or rel == "..":
            raise GitSecurityError(f"Resolved Git path escapes repository root: {path!r}")
        for part in rel.split("/"):
            if part == ".git" or part.startswith("-"):
                raise GitSecurityError(f"Unsafe resolved Git path component {part!r} in {path!r}")
        return rel

    @staticmethod
    def _validate_branch_name(branch_name: str) -> str:
        """Validate a local Git branch name against flag injection and invalid ref syntax."""
        if not isinstance(branch_name, str) or not branch_name.strip():
            raise GitSecurityError("Branch name must be a non-empty string.")
        name = branch_name.strip()
        if (
            name.startswith("-")
            or name.startswith("/")
            or name.endswith("/")
            or name.endswith(".")
            or name.endswith(".lock")
            or name == "@"
            or _BRANCH_FORBIDDEN_RE.search(name)
        ):
            raise GitSecurityError(f"Invalid or unsafe Git branch name: {branch_name!r}")
        return name

    def _run_git(
        self,
        subcommand: str,
        args: Sequence[str] = (),
        *,
        extra_config: Optional[Sequence[str]] = None,
        check: bool = True,
        timeout: float = 30.0,
    ) -> subprocess.CompletedProcess:
        """Execute a strictly local Git command with passive .git/config RCE guards and `shell=False`."""
        cmd_name = str(subcommand).strip()
        if cmd_name in _FORBIDDEN_REMOTE_SUBCOMMANDS or cmd_name not in _ALLOWED_LOCAL_SUBCOMMANDS:
            raise GitSecurityError(
                f"Git subcommand {cmd_name!r} is forbidden by LocalGitService (strictly local-only)."
            )

        argv: List[str] = ["git", *SAFE_GIT_CONFIG_ARGS]
        if extra_config:
            for item in extra_config:
                item_str = str(item)
                key_low = item_str.split("=", 1)[0].strip().lower()
                if key_low in ("core.fsmonitor", "diff.external", "credential.helper"):
                    raise GitSecurityError(f"Refusing to override hardened Git config key: {key_low!r}")
                argv.extend(["-c", item_str])
        argv.append(cmd_name)
        argv.extend(str(a) for a in args)

        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["LC_ALL"] = "C"

        proc = subprocess.run(
            argv,
            cwd=self.repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=timeout,
            env=env,
        )
        if check and proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or f"git {cmd_name} failed").strip()
            raise GitCommandError(err_msg)
        return proc

    def _has_head_commit(self) -> bool:
        proc = self._run_git("rev-parse", ["--verify", "HEAD"], check=False)
        return proc.returncode == 0

    def _resolve_commit_identity(
        self,
        author_name: Optional[str],
        author_email: Optional[str],
    ) -> List[str]:
        """Ensure local commits never fail due to unset global git user.name / user.email."""
        cfg: List[str] = []
        name = author_name
        if not name:
            proc_name = self._run_git("config", ["--get", "user.name"], check=False)
            if proc_name.returncode != 0 or not proc_name.stdout.strip():
                name = self.DEFAULT_AUTHOR_NAME
        if name:
            cfg.append(f"user.name={name}")

        email = author_email
        if not email:
            proc_email = self._run_git("config", ["--get", "user.email"], check=False)
            if proc_email.returncode != 0 or not proc_email.stdout.strip():
                email = self.DEFAULT_AUTHOR_EMAIL
        if email:
            cfg.append(f"user.email={email}")
        return cfg

    # ---- Public Local Git Operations ----

    def is_repo(self) -> bool:
        """Return `True` if `repo_root` is inside a valid local Git working tree."""
        if not os.path.isdir(self.repo_root):
            return False
        proc = self._run_git("rev-parse", ["--is-inside-work-tree"], check=False)
        return proc.returncode == 0 and proc.stdout.strip().lower() == "true"

    def init(self, initial_branch: str = "main") -> bool:
        """Initialize a strictly local Git repository at `repo_root`."""
        branch = self._validate_branch_name(initial_branch)
        os.makedirs(self.repo_root, exist_ok=True)
        proc = self._run_git("init", ["-b", branch], check=False)
        if proc.returncode != 0:
            # Compatibility fallback for older Git versions without `init -b`
            self._run_git("init", [], check=True)
            self._run_git("symbolic-ref", ["HEAD", f"refs/heads/{branch}"], check=False)
        return self.is_repo()

    def status(self) -> List[GitFileStatus]:
        """Return parsed working-tree and index file statuses using NUL-delimited porcelain output."""
        if not self.is_repo():
            return []
        proc = self._run_git("status", ["--porcelain=v1", "-z", "-uall"], check=True)
        raw = proc.stdout
        if not raw:
            return []

        tokens = raw.split("\x00")
        results: List[GitFileStatus] = []
        idx = 0
        while idx < len(tokens):
            entry = tokens[idx]
            idx += 1
            if not entry or len(entry) < 4:
                continue
            x_code = entry[0]
            y_code = entry[1]
            rel_path = entry[3:]
            # Renames and copies emit a second NUL-delimited source path immediately after
            if x_code in ("R", "C") or y_code in ("R", "C"):
                idx += 1
            untracked = x_code == "?" and y_code == "?"
            staged = (not untracked) and (x_code not in (" ", "?"))
            unstaged = (not untracked) and (y_code not in (" ", "?"))
            results.append(
                GitFileStatus(
                    path=rel_path,
                    index_status=x_code,
                    worktree_status=y_code,
                    staged=staged,
                    unstaged=unstaged,
                    untracked=untracked,
                )
            )
        return results

    def diff(self, path: Optional[str] = None, *, staged: bool = False) -> str:
        """Return unified diff for a file (or entire repo), synthesizing a preview for untracked files."""
        if not self.is_repo():
            return ""

        rel_path: Optional[str] = None
        if path is not None:
            rel_path = self._validate_repo_path(path)

        args: List[str] = ["--no-color", "--no-ext-diff"]
        if staged:
            args.append("--cached")
        if rel_path is not None:
            args.extend(["--", rel_path])

        proc = self._run_git("diff", args, check=True)
        if proc.stdout:
            return proc.stdout

        # If requesting diff for a specific untracked file, build a clean unified diff against /dev/null
        if rel_path is not None and not staged:
            full_path = PathSecurity.safe_join(self.repo_root, rel_path)
            if os.path.isfile(full_path):
                is_tracked = (
                    self._run_git("ls-files", ["--error-unmatch", "--", rel_path], check=False).returncode == 0
                )
                if not is_tracked:
                    try:
                        with open(full_path, "r", encoding="utf-8", errors="replace") as fh:
                            lines = fh.read().splitlines(keepends=True)
                        return "".join(
                            difflib.unified_diff(
                                [],
                                lines,
                                fromfile="/dev/null",
                                tofile=f"b/{rel_path}",
                            )
                        )
                    except OSError as exc:
                        log_suppressed(_logger, f"Failed reading untracked file for diff preview: {rel_path}", exc)
        return ""

    def stage(self, path: str) -> None:
        """Stage a validated repository file using `--` flag-injection protection."""
        rel_path = self._validate_repo_path(path)
        self._run_git("add", ["--", rel_path], check=True)

    def stage_all(self) -> None:
        """Stage all modified and untracked files strictly inside `repo_root`."""
        self._run_git("add", ["-A", "--", "."], check=True)

    def unstage(self, path: str) -> None:
        """Unstage a validated repository file cleanly (handles both normal and unborn HEAD)."""
        rel_path = self._validate_repo_path(path)
        if self._has_head_commit():
            self._run_git("reset", ["HEAD", "--", rel_path], check=True)
        else:
            self._run_git("rm", ["--cached", "--", rel_path], check=True)

    def commit(
        self,
        message: str,
        *,
        author_name: Optional[str] = None,
        author_email: Optional[str] = None,
    ) -> GitCommitInfo:
        """Create a strictly local commit from staged changes and return its metadata."""
        msg = str(message or "").strip()
        if not msg:
            raise ValueError("Commit message cannot be empty.")
        identity_cfg = self._resolve_commit_identity(author_name, author_email)
        self._run_git("commit", ["-m", msg], extra_config=identity_cfg, check=True)
        commits = self.log(limit=1)
        if not commits:
            raise GitCommandError("Commit succeeded but HEAD commit could not be inspected.")
        return commits[0]

    def log(self, limit: int = 25) -> List[GitCommitInfo]:
        """Return up to `limit` recent local commits (empty list on unborn HEAD)."""
        if not self.is_repo() or not self._has_head_commit():
            return []
        count = max(1, min(int(limit), 500))
        fmt = "%H%x1f%h%x1f%an%x1f%ad%x1f%s%x1e"
        proc = self._run_git(
            "log",
            [f"-n{count}", "--date=short", f"--pretty=format:{fmt}"],
            check=True,
        )
        entries: List[GitCommitInfo] = []
        for record in proc.stdout.split("\x1e"):
            rec = record.strip("\r\n")
            if not rec:
                continue
            parts = rec.split("\x1f")
            if len(parts) < 5:
                continue
            entries.append(
                GitCommitInfo(
                    commit_hash=parts[0],
                    short_hash=parts[1],
                    author=parts[2],
                    date=parts[3],
                    message=parts[4],
                )
            )
        return entries

    def current_branch(self) -> str:
        """Return the active local branch name (including unborn initial branch)."""
        if not self.is_repo():
            return ""
        proc = self._run_git("symbolic-ref", ["--short", "HEAD"], check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
        proc_rev = self._run_git("rev-parse", ["--short", "HEAD"], check=False)
        if proc_rev.returncode == 0 and proc_rev.stdout.strip():
            return f"detached@{proc_rev.stdout.strip()}"
        return ""

    def branches(self) -> List[str]:
        """Return sorted local branch names (never remote-tracking refs)."""
        if not self.is_repo():
            return []
        proc = self._run_git("branch", ["--list", "--format=%(refname:short)"], check=True)
        branch_list = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        if not branch_list:
            cur = self.current_branch()
            if cur and not cur.startswith("detached@"):
                branch_list = [cur]
        return branch_list

    def create_branch(self, branch_name: str, *, checkout: bool = True) -> str:
        """Create a new local branch (optionally checking it out immediately)."""
        name = self._validate_branch_name(branch_name)
        if checkout:
            self._run_git("checkout", ["-b", name], check=True)
        else:
            self._run_git("branch", ["--", name], check=True)
        return name

    def checkout_branch(self, branch_name: str) -> str:
        """Switch working tree to an existing local branch (disambiguated via `--`)."""
        name = self._validate_branch_name(branch_name)
        self._run_git("checkout", [name, "--"], check=True)
        return name

    def revert_file(self, path: str) -> None:
        """Restore a tracked file to HEAD (discarding local unstaged/staged modifications)."""
        rel_path = self._validate_repo_path(path)
        if not self._has_head_commit():
            raise GitCommandError("Cannot revert file before an initial commit exists.")
        is_tracked = (
            self._run_git("ls-files", ["--error-unmatch", "--", rel_path], check=False).returncode == 0
        )
        if not is_tracked:
            raise GitCommandError(f"Refusing to revert untracked file: {rel_path!r}")
        self._run_git("checkout", ["HEAD", "--", rel_path], check=True)


# ---------------------------------------------------------------------------
# Color-Coded Unified Diff HTML Renderer
# ---------------------------------------------------------------------------


def render_diff_html(diff_text: str, *, mode: str = "light") -> str:
    """Render unified diff text as sanitized, theme-harmonized HTML."""
    tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
    add_bg = "#19382a" if mode == "dark" else ("#e4f2e8" if mode == "light" else "#e5ecd8")
    del_bg = "#3e1d20" if mode == "dark" else ("#fae4e4" if mode == "light" else "#f2dfd9")
    hunk_bg = tok["accent_subtle"]

    if not diff_text or not diff_text.strip():
        return (
            f'<div style="font-family:monospace; color:{tok["text_muted"]}; padding:10px;">'
            "No diff changes to preview."
            "</div>"
        )

    rows: List[str] = []
    for raw_line in diff_text.splitlines():
        esc = html.escape(raw_line)
        if raw_line.startswith("+++") or raw_line.startswith("---") or raw_line.startswith("diff --git"):
            style = f"color:{tok['text_muted']}; font-weight:600;"
        elif raw_line.startswith("@@"):
            style = f"background-color:{hunk_bg}; color:{tok['accent']}; font-weight:600;"
        elif raw_line.startswith("+"):
            style = f"background-color:{add_bg}; color:{tok['success']};"
        elif raw_line.startswith("-"):
            style = f"background-color:{del_bg}; color:{tok['danger']};"
        else:
            style = f"color:{tok['text']};"
        rows.append(f'<div style="white-space:pre; {style}">{esc or "&nbsp;"}</div>')

    return (
        f'<div style="font-family:monospace; font-size:12px; background:{tok["editor_bg"]}; '
        f'color:{tok["text"]}; padding:8px; line-height:1.45;">'
        + "".join(rows)
        + "</div>"
    )


# ---------------------------------------------------------------------------
# Visual Local Git Collaboration Qt Panel
# ---------------------------------------------------------------------------


class GitCollabPanel(QWidget):
    """Offline visual local Git collaboration panel themed across Light, Dark, and Book Sepia."""

    status_message = Signal(str)
    repository_changed = Signal(str)

    def __init__(self, repo_path: Optional[str] = None, parent: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("GitCollabPanel")

        self._repo_path: Optional[str] = None
        self._service: Optional[LocalGitService] = None
        self._theme_mode: str = "light"
        self._status_entries: List[GitFileStatus] = []
        self._selected_file: Optional[str] = None
        self._current_diff_text: str = ""
        self._loading_ui: bool = False
        self.file_checkboxes: Dict[str, QCheckBox] = {}
        self._file_row_widgets: List[Any] = []

        self._build_ui()
        self.apply_theme("light")
        if repo_path:
            self.set_repo_path(repo_path)
        apply_accessibility_metadata(self)

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        # ---- Top Branch & Repo Action Bar ----
        self.branch_bar = QFrame(self)
        self.branch_bar.setObjectName("GitBranchBar")
        bar_layout = QHBoxLayout(self.branch_bar)
        bar_layout.setContentsMargins(8, 6, 8, 6)
        bar_layout.setSpacing(6)

        self.lbl_branch = QLabel(t("git.branch"), self.branch_bar)
        self.branch_combo = QComboBox(self.branch_bar)
        self.branch_combo.setObjectName("GitBranchCombo")
        self.branch_combo.setToolTip("Select local Git branch")
        self.branch_combo.currentIndexChanged.connect(self._on_branch_combo_changed)

        self.btn_new_branch = QPushButton(t("git.new_branch"), self.branch_bar)
        self.btn_new_branch.setObjectName("GitNewBranchBtn")
        self.btn_new_branch.setToolTip("Create and switch to a new local Git branch")
        self.btn_new_branch.clicked.connect(self._on_new_branch_clicked)

        self.btn_init_repo = QPushButton(t("git.init_repo"), self.branch_bar)
        self.btn_init_repo.setObjectName("GitInitRepoBtn")
        self.btn_init_repo.setToolTip("Initialize a local-only Git repository in the project folder")
        self.btn_init_repo.clicked.connect(self._on_init_repo_clicked)

        self.btn_refresh = QPushButton(t("git.refresh"), self.branch_bar)
        self.btn_refresh.setObjectName("GitRefreshBtn")
        self.btn_refresh.setToolTip("Refresh local Git status, diff, and commit history")
        self.btn_refresh.clicked.connect(self._on_refresh_clicked)

        self.lbl_status_summary = QLabel(t("git.no_repo"), self.branch_bar)
        self.lbl_status_summary.setObjectName("GitStatusSummary")

        bar_layout.addWidget(self.lbl_branch)
        bar_layout.addWidget(self.branch_combo)
        bar_layout.addWidget(self.btn_new_branch)
        bar_layout.addWidget(self.btn_init_repo)
        bar_layout.addWidget(self.btn_refresh)
        bar_layout.addStretch(1)
        bar_layout.addWidget(self.lbl_status_summary)
        root_layout.addWidget(self.branch_bar)

        # ---- Center Horizontal Splitter (Left: Changed Files | Right: Diff Preview) ----
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.main_splitter.setChildrenCollapsible(False)

        # Left Pane: Modified / Untracked Files + Stage/Unstage Checkboxes
        self.files_frame = QFrame(self.main_splitter)
        self.files_frame.setObjectName("GitFilesPane")
        files_layout = QVBoxLayout(self.files_frame)
        files_layout.setContentsMargins(6, 6, 6, 6)
        files_layout.setSpacing(6)

        files_hdr_row = QHBoxLayout()
        self.lbl_files_header = QLabel(t("git.files_header"), self.files_frame)
        self.btn_stage_all = QPushButton(t("git.stage_all"), self.files_frame)
        self.btn_stage_all.setObjectName("GitStageAllBtn")
        self.btn_stage_all.setToolTip("Stage all local modified and untracked files")
        self.btn_stage_all.clicked.connect(self._on_stage_all_clicked)

        self.btn_revert_file = QPushButton(t("git.revert_file"), self.files_frame)
        self.btn_revert_file.setObjectName("GitRevertFileBtn")
        self.btn_revert_file.setToolTip("Revert the selected tracked file back to HEAD")
        self.btn_revert_file.clicked.connect(self._on_revert_file_clicked)

        files_hdr_row.addWidget(self.lbl_files_header)
        files_hdr_row.addStretch(1)
        files_hdr_row.addWidget(self.btn_stage_all)
        files_hdr_row.addWidget(self.btn_revert_file)
        files_layout.addLayout(files_hdr_row)

        self.files_scroll = QScrollArea(self.files_frame)
        self.files_scroll.setObjectName("GitFilesScroll")
        self.files_scroll.setWidgetResizable(True)
        self.files_container = QWidget(self.files_scroll)
        self.files_container_layout = QVBoxLayout(self.files_container)
        self.files_container_layout.setContentsMargins(4, 4, 4, 4)
        self.files_container_layout.setSpacing(4)
        self.files_scroll.setWidget(self.files_container)
        files_layout.addWidget(self.files_scroll, 1)

        # Commit Input Row
        commit_row = QHBoxLayout()
        self.commit_message_edit = QLineEdit(self.files_frame)
        self.commit_message_edit.setObjectName("GitCommitMessageEdit")
        self.commit_message_edit.setPlaceholderText(t("git.commit_placeholder"))
        self.commit_message_edit.setToolTip("Local commit summary message")
        self.commit_message_edit.returnPressed.connect(self._on_commit_clicked)

        self.btn_commit = QPushButton(t("git.commit_locally"), self.files_frame)
        self.btn_commit.setObjectName("GitCommitLocalBtn")
        self.btn_commit.setToolTip("Commit staged files strictly to the local Git repository")
        self.btn_commit.clicked.connect(self._on_commit_clicked)

        commit_row.addWidget(self.commit_message_edit, 1)
        commit_row.addWidget(self.btn_commit)
        files_layout.addLayout(commit_row)

        self.main_splitter.addWidget(self.files_frame)

        # Right Pane: Color-Coded Unified Diff Preview
        self.diff_frame = QFrame(self.main_splitter)
        self.diff_frame.setObjectName("GitDiffPane")
        diff_layout = QVBoxLayout(self.diff_frame)
        diff_layout.setContentsMargins(6, 6, 6, 6)
        diff_layout.setSpacing(4)

        self.lbl_diff_header = QLabel(t("git.diff_preview"), self.diff_frame)
        self.diff_preview = QTextBrowser(self.diff_frame)
        self.diff_preview.setObjectName("GitDiffPreview")
        self.diff_preview.setToolTip("Color-coded unified diff preview for selected file")
        diff_layout.addWidget(self.lbl_diff_header)
        diff_layout.addWidget(self.diff_preview, 1)

        self.main_splitter.addWidget(self.diff_frame)
        self.main_splitter.setSizes([380, 560])
        root_layout.addWidget(self.main_splitter, 3)

        # ---- Bottom Pane: Recent Local Commit History Table ----
        self.history_frame = QFrame(self)
        self.history_frame.setObjectName("GitHistoryPane")
        hist_layout = QVBoxLayout(self.history_frame)
        hist_layout.setContentsMargins(6, 6, 6, 6)
        hist_layout.setSpacing(4)

        self.lbl_history_header = QLabel(t("git.commit_history"), self.history_frame)
        self.history_table = QTableWidget(0, 4, self.history_frame)
        self.history_table.setObjectName("GitHistoryTable")
        self.history_table.setToolTip("Recent local Git commits")
        self.history_table.setHorizontalHeaderLabels(["Commit", "Message", "Author", "Date"])
        self.history_table.setAlternatingRowColors(True)
        if QT_AVAILABLE and hasattr(self.history_table, "setEditTriggers"):
            try:
                self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
                self.history_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            except Exception as exc:
                log_suppressed(_logger, "Failed configuring QTableWidget edit/selection policies", exc)
        hist_layout.addWidget(self.lbl_history_header)
        hist_layout.addWidget(self.history_table, 1)
        root_layout.addWidget(self.history_frame, 2)

    # ---- Repository & Programmatic Control API ----

    @property
    def service(self) -> Optional[LocalGitService]:
        return self._service

    @property
    def repo_path(self) -> Optional[str]:
        return self._repo_path

    def set_repo_path(self, repo_path: str) -> None:
        """Bind panel to a local project directory and refresh status/history."""
        self._repo_path = os.path.realpath(os.path.abspath(str(repo_path)))
        self._service = LocalGitService(self._repo_path)
        self.refresh()

    def init_repository(self, initial_branch: str = "main") -> bool:
        """Initialize a local Git repository in the bound directory."""
        if self._service is None:
            return False
        ok = self._service.init(initial_branch=initial_branch)
        self.refresh()
        if ok:
            self.status_message.emit(f"Initialized local Git repository ({initial_branch})")
            self.repository_changed.emit(self._service.repo_root)
        return ok

    def refresh(self) -> None:
        """Reload local branches, changed files, active diff preview, and recent commits."""
        self._loading_ui = True
        try:
            if self._service is None or not self._service.is_repo():
                self._status_entries = []
                self.branch_combo.clear()
                self._rebuild_file_rows([])
                self._populate_history([])
                self._current_diff_text = ""
                self.diff_preview.setHtml(render_diff_html("", mode=self._theme_mode))
                self.lbl_status_summary.setText(t("git.no_repo"))
                self.btn_init_repo.setVisible(True)
                return

            self.btn_init_repo.setVisible(False)
            cur_branch = self._service.current_branch()
            branch_list = self._service.branches()
            self.branch_combo.blockSignals(True)
            self.branch_combo.clear()
            for br in branch_list:
                self.branch_combo.addItem(br, br)
            idx = self.branch_combo.findData(cur_branch)
            if idx >= 0:
                self.branch_combo.setCurrentIndex(idx)
            self.branch_combo.blockSignals(False)

            self._status_entries = self._service.status()
            self._rebuild_file_rows(self._status_entries)

            if not self._status_entries:
                self.lbl_status_summary.setText(t("git.status_clean"))
                self._selected_file = None
                self._current_diff_text = ""
                self.diff_preview.setHtml(render_diff_html("", mode=self._theme_mode))
            else:
                self.lbl_status_summary.setText(
                    t("git.status_changes", count=len(self._status_entries))
                )
                valid_paths = [entry.path for entry in self._status_entries]
                if self._selected_file not in valid_paths:
                    self._selected_file = valid_paths[0]
                self._load_diff_for_file(self._selected_file)

            commits = self._service.log(limit=25)
            self._populate_history(commits)
        except Exception as exc:
            log_suppressed(_logger, "Failed refreshing GitCollabPanel state", exc)
            self.status_message.emit(f"Git refresh warning: {exc}")
        finally:
            self._loading_ui = False
            apply_accessibility_metadata(self)

    def _clear_file_rows(self) -> None:
        self.file_checkboxes.clear()
        for row_widget in self._file_row_widgets:
            if hasattr(row_widget, "setParent"):
                try:
                    row_widget.setParent(None)
                except Exception as exc:
                    log_suppressed(_logger, "Failed detaching Git file row widget", exc)
            if QT_AVAILABLE and hasattr(row_widget, "deleteLater"):
                row_widget.deleteLater()
        self._file_row_widgets.clear()

    def _rebuild_file_rows(self, entries: List[GitFileStatus]) -> None:
        self._clear_file_rows()
        for entry in entries:
            row_frame = QFrame(self.files_container)
            row_layout = QHBoxLayout(row_frame)
            row_layout.setContentsMargins(4, 2, 4, 2)
            row_layout.setSpacing(6)

            chk = QCheckBox(f"[{entry.status_code.strip() or 'M'}] {entry.path}", row_frame)
            chk.setObjectName(f"GitStageCheck_{entry.path}")
            chk.setToolTip(f"Stage or unstage {entry.path} ({entry.label})")
            chk.blockSignals(True)
            chk.setChecked(entry.staged and not entry.unstaged)
            chk.blockSignals(False)
            chk.toggled.connect(lambda checked, p=entry.path: self._on_file_checkbox_toggled(p, checked))

            btn_diff = QPushButton("Diff", row_frame)
            btn_diff.setObjectName(f"GitInspectDiff_{entry.path}")
            btn_diff.setToolTip(f"Inspect unified diff for {entry.path}")
            btn_diff.clicked.connect(lambda _c=False, p=entry.path: self.select_file(p))

            row_layout.addWidget(chk, 1)
            row_layout.addWidget(btn_diff)
            self.files_container_layout.addWidget(row_frame)

            self.file_checkboxes[entry.path] = chk
            self._file_row_widgets.append(row_frame)

    def _populate_history(self, commits: List[GitCommitInfo]) -> None:
        self.history_table.clearContents()
        self.history_table.setRowCount(len(commits))
        for row_idx, commit in enumerate(commits):
            self.history_table.setItem(row_idx, 0, QTableWidgetItem(commit.short_hash))
            self.history_table.setItem(row_idx, 1, QTableWidgetItem(commit.message))
            self.history_table.setItem(row_idx, 2, QTableWidgetItem(commit.author))
            self.history_table.setItem(row_idx, 3, QTableWidgetItem(commit.date))

    def _load_diff_for_file(self, path: Optional[str]) -> None:
        if self._service is None or not path:
            self._current_diff_text = ""
            self.diff_preview.setHtml(render_diff_html("", mode=self._theme_mode))
            return
        entry = next((e for e in self._status_entries if e.path == path), None)
        staged_only = bool(entry is not None and entry.staged and not entry.unstaged)
        diff_text = self._service.diff(path, staged=staged_only)
        if not diff_text and entry is not None and entry.staged:
            diff_text = self._service.diff(path, staged=True)
        self._current_diff_text = diff_text
        self.diff_preview.setHtml(render_diff_html(diff_text, mode=self._theme_mode))

    def select_file(self, path: str) -> str:
        """Select a file and update the color-coded unified diff preview."""
        self._selected_file = path
        self._load_diff_for_file(path)
        return self._current_diff_text

    def toggle_stage_file(self, path: str, staged: bool) -> None:
        """Stage or unstage a single file and refresh UI."""
        if self._service is None:
            return
        if staged:
            self._service.stage(path)
            self.status_message.emit(f"Staged {path}")
        else:
            self._service.unstage(path)
            self.status_message.emit(f"Unstaged {path}")
        self.refresh()

    def commit_staged(self, message: Optional[str] = None) -> Optional[GitCommitInfo]:
        """Commit staged files strictly locally and clear the commit input box."""
        if self._service is None:
            return None
        msg = (message if message is not None else self.commit_message_edit.text()).strip()
        if not msg:
            self.status_message.emit("Enter a commit message before committing locally.")
            return None
        info = self._service.commit(msg)
        self.commit_message_edit.setText("")
        self.refresh()
        self.status_message.emit(f"Committed locally: {info.short_hash} — {info.message}")
        self.repository_changed.emit(self._service.repo_root)
        return info

    def create_branch(self, branch_name: str, *, checkout: bool = True) -> Optional[str]:
        """Create a new local Git branch and refresh."""
        if self._service is None:
            return None
        created = self._service.create_branch(branch_name, checkout=checkout)
        self.refresh()
        self.status_message.emit(f"Created local branch '{created}'")
        self.repository_changed.emit(self._service.repo_root)
        return created

    def checkout_branch(self, branch_name: str) -> Optional[str]:
        """Switch to an existing local Git branch and refresh."""
        if self._service is None:
            return None
        active = self._service.checkout_branch(branch_name)
        self.refresh()
        self.status_message.emit(f"Checked out local branch '{active}'")
        self.repository_changed.emit(self._service.repo_root)
        return active

    def revert_selected_file(self) -> bool:
        """Revert the currently selected tracked file back to HEAD."""
        if self._service is None or not self._selected_file:
            return False
        target = self._selected_file
        self._service.revert_file(target)
        self.refresh()
        self.status_message.emit(f"Reverted {target} to HEAD")
        self.repository_changed.emit(self._service.repo_root)
        return True

    # ---- 3-Theme Styling (Light / Dark / Book Sepia) ----

    def apply_theme(self, theme_name: Any = "light", *, mode: Optional[str] = None) -> str:
        """Apply Light (`'light'`), Dark (`'dark'`), or Book Sepia (`'sepia'`) styling."""
        if isinstance(theme_name, bool):
            canonical = normalize_theme_mode(mode=mode, dark=theme_name)
        else:
            canonical = normalize_theme_mode(mode=str(mode or theme_name or "light"), dark=False)
        self._theme_mode = canonical
        tok = get_theme_tokens(dark=(canonical == "dark"), mode=canonical)

        qss = (
            f"QWidget#GitCollabPanel {{ background-color: {tok['bg']}; color: {tok['text']}; }}\n"
            f"QFrame#GitBranchBar, QFrame#GitFilesPane, QFrame#GitDiffPane, QFrame#GitHistoryPane {{"
            f" background-color: {tok['surface']}; border: 1px solid {tok['border']}; border-radius: 6px; }}\n"
            f"QLineEdit#GitCommitMessageEdit, QComboBox#GitBranchCombo {{"
            f" background-color: {tok['input_bg']}; color: {tok['text']}; border: 1px solid {tok['border']};"
            f" border-radius: 4px; padding: 4px 8px; }}\n"
            f"QTextBrowser#GitDiffPreview, QTableWidget#GitHistoryTable {{"
            f" background-color: {tok['editor_bg']}; color: {tok['text']}; border: 1px solid {tok['border']};"
            f" alternate-background-color: {tok['surface_alt']}; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 10px; }}\n"
            f"QPushButton#GitCommitLocalBtn {{ background-color: {tok['accent']}; color: #ffffff;"
            f" border: 1px solid {tok['accent_pressed']}; font-weight: 600; }}\n"
            f"QLabel#GitStatusSummary {{ color: {tok['text_muted']}; font-weight: 600; }}\n"
        )
        self.setStyleSheet(qss)
        self.diff_preview.setHtml(render_diff_html(self._current_diff_text, mode=canonical))
        return canonical

    def retranslate_ui(self) -> None:
        """Refresh visible button/header strings from the active `i18n` locale."""
        self.lbl_branch.setText(t("git.branch"))
        self.btn_new_branch.setText(t("git.new_branch"))
        self.btn_init_repo.setText(t("git.init_repo"))
        self.btn_refresh.setText(t("git.refresh"))
        self.lbl_files_header.setText(t("git.files_header"))
        self.btn_stage_all.setText(t("git.stage_all"))
        self.btn_revert_file.setText(t("git.revert_file"))
        self.commit_message_edit.setPlaceholderText(t("git.commit_placeholder"))
        self.btn_commit.setText(t("git.commit_locally"))
        self.lbl_diff_header.setText(t("git.diff_preview"))
        self.lbl_history_header.setText(t("git.commit_history"))

    # ---- Qt Slot Wrappers ----

    def _on_init_repo_clicked(self, _checked: bool = False) -> None:
        try:
            self.init_repository()
        except Exception as exc:
            log_suppressed(_logger, "Interactive local Git init failed", exc)
            QMessageBox.warning(self, "Local Git Init Failed", str(exc))

    def _on_refresh_clicked(self, _checked: bool = False) -> None:
        self.refresh()

    def _on_branch_combo_changed(self, *_args: Any) -> None:
        if self._loading_ui or self._service is None:
            return
        target = self.branch_combo.currentData() or self.branch_combo.currentText()
        if target and target != self._service.current_branch():
            try:
                self.checkout_branch(str(target))
            except Exception as exc:
                log_suppressed(_logger, f"Failed checking out local branch {target!r}", exc)
                QMessageBox.warning(self, "Branch Checkout Failed", str(exc))
                self.refresh()

    def _on_new_branch_clicked(self, _checked: bool = False) -> None:
        if self._service is None:
            return
        name, ok = QInputDialog.getText(self, "New Local Git Branch", "Branch name:")
        if not ok or not str(name).strip():
            return
        try:
            self.create_branch(str(name).strip(), checkout=True)
        except Exception as exc:
            log_suppressed(_logger, f"Failed creating local branch {name!r}", exc)
            QMessageBox.warning(self, "Create Branch Failed", str(exc))

    def _on_file_checkbox_toggled(self, path: str, checked: bool) -> None:
        if self._loading_ui:
            return
        try:
            self.toggle_stage_file(path, bool(checked))
        except Exception as exc:
            log_suppressed(_logger, f"Failed toggling stage state for {path!r}", exc)
            QMessageBox.warning(self, "Stage / Unstage Failed", str(exc))
            self.refresh()

    def _on_stage_all_clicked(self, _checked: bool = False) -> None:
        if self._service is None:
            return
        try:
            self._service.stage_all()
            self.refresh()
            self.status_message.emit("Staged all local changes")
        except Exception as exc:
            log_suppressed(_logger, "Stage All failed", exc)
            QMessageBox.warning(self, "Stage All Failed", str(exc))

    def _on_revert_file_clicked(self, _checked: bool = False) -> None:
        try:
            self.revert_selected_file()
        except Exception as exc:
            log_suppressed(_logger, "Revert File failed", exc)
            QMessageBox.warning(self, "Revert File Failed", str(exc))

    def _on_commit_clicked(self, _checked: bool = False) -> None:
        try:
            self.commit_staged()
        except Exception as exc:
            log_suppressed(_logger, "Local Git commit failed", exc)
            QMessageBox.warning(self, "Local Commit Failed", str(exc))


__all__ = [
    "GitCommandError",
    "GitSecurityError",
    "GitFileStatus",
    "GitCommitInfo",
    "LocalGitService",
    "GitCollabPanel",
    "render_diff_html",
]
