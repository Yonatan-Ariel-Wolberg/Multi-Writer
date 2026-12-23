"""
Multi-Writer — Overleaf / VS Code-Style Physical Project File Explorer
======================================================================
Module:       multi_writer.ui.project_file_explorer
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, pathlib, time, typing);
              multi_writer.core.{logging_utils,security};
              multi_writer.ui.{qt_compat,theme}

Purpose:
    Implements `ProjectFileExplorerWidget` (`QWidget`) and
    `ProjectFileExplorerDock` (`QDockWidget`) — an Overleaf / VS Code-grade
    physical project file browser and nested directory tree side panel for
    Multi-Writer Desktop.

Key Invariants & Design Notes:
    - PySide6-first via `multi_writer.ui.qt_compat` with complete headless
      fallback stubs (zero `PyQt6` imports, 100% offline, zero external network).
    - Strict symlink-aware path containment via `Path.resolve()` and
      `Path.is_relative_to()` on every scan entry and every `create_file` /
      `create_dir` call — blocks `../` traversal, absolute-path injection,
      NUL bytes, and symlink escapes out of `project_root`.
    - Automatically skips build/VCS noise directories (`.git`, `__pycache__`,
      `.venv`, `venv`, `node_modules`, `.pytest_cache`, `.mypy_cache`,
      `.ruff_cache`, `dist`, `build`, `.tox`, `.eggs`) and guards against
      symlink directory cycles.
    - Full 3-theme parity (`"light"`, `"dark"`, `"sepia"`) via
      `get_theme_tokens()` and 6-locale live i18n (`en`, `es`, `fr`, `de`,
      `ar`, `he`) with RTL layout support via `retranslate_ui()`.
    - 100% headless-safe: zero blocking modal dialogs during programmatic
      construction or API calls; zero silent `except ...: pass` blocks.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Set, Tuple, Union

from ..core.logging_utils import get_logger, log_suppressed
from ..core.security import SecurityError
from .qt_compat import (
    QT_AVAILABLE,
    QtCore,
    QtGui,
    QtWidgets,
    Signal,
    pyqtSignal,
)
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.project_file_explorer")


# ---------------------------------------------------------------------------
# Security, Noise Filtering, Routing & Badge Constants
# ---------------------------------------------------------------------------

NOISE_DIRS: FrozenSet[str] = frozenset({
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".tox",
    ".eggs",
})

STUDIO_ROUTES: Tuple[str, ...] = (
    "latex",
    "markdown",
    "word",
    "datastudio",
    "sql",
    "references",
    "notebook",
    "preview",
    "code",
)

EXTENSION_ROUTES: Dict[str, str] = {
    # LaTeX studio
    ".tex": "latex",
    ".sty": "latex",
    ".cls": "latex",
    ".ltx": "latex",
    # Markdown / plain text editor
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "markdown",
    ".rst": "markdown",
    # Word / Office editor
    ".docx": "word",
    ".odt": "word",
    ".rtf": "word",
    # Data Studio / spreadsheets & tables
    ".csv": "datastudio",
    ".tsv": "datastudio",
    ".xlsx": "datastudio",
    ".xls": "datastudio",
    ".parquet": "datastudio",
    # SQL Studio / databases
    ".sql": "sql",
    ".sqlite": "sql",
    ".sqlite3": "sql",
    ".db": "sql",
    # References / citation library
    ".bib": "references",
    ".ris": "references",
    ".csl": "references",
    # Computational Notebook Studio
    ".ipynb": "notebook",
    # Diagram / Vector / Image Preview
    ".mmd": "preview",
    ".svg": "preview",
    ".png": "preview",
    ".jpg": "preview",
    ".jpeg": "preview",
    # Source code & configuration
    ".py": "code",
    ".rs": "code",
    ".js": "code",
    ".ts": "code",
    ".json": "code",
    ".toml": "code",
    ".yaml": "code",
    ".yml": "code",
}

FILE_TYPE_BADGES: Dict[str, str] = {
    ".tex": "TEX",
    ".sty": "STY",
    ".cls": "CLS",
    ".ltx": "LTX",
    ".md": "MD",
    ".markdown": "MD",
    ".txt": "TXT",
    ".rst": "RST",
    ".docx": "DOCX",
    ".odt": "ODT",
    ".rtf": "RTF",
    ".csv": "CSV",
    ".tsv": "TSV",
    ".xlsx": "XLSX",
    ".xls": "XLS",
    ".parquet": "PARQ",
    ".sql": "SQL",
    ".sqlite": "SQL",
    ".sqlite3": "SQL",
    ".db": "SQL",
    ".bib": "BIB",
    ".ris": "RIS",
    ".csl": "CSL",
    ".ipynb": "IPYNB",
    ".mmd": "MMD",
    ".svg": "SVG",
    ".png": "PNG",
    ".jpg": "JPG",
    ".jpeg": "JPG",
    ".py": "PY",
    ".rs": "RS",
    ".js": "JS",
    ".ts": "TS",
    ".json": "JSON",
    ".toml": "TOML",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".pdf": "PDF",
    ".pptx": "PPTX",
}

EXPLORER_I18N: Dict[str, Dict[str, str]] = {
    "en": {
        "title": "Project Files",
        "header": "PROJECT FILES",
        "search_placeholder": "Filter files...",
        "new_file": "+ File",
        "new_folder": "+ Folder",
        "refresh": "Refresh",
        "open_folder": "Open Folder",
        "new_file_tip": "Create a new file (supports nested paths like chapters/ch4.tex)",
        "new_folder_tip": "Create a new folder (supports nested paths like appendices/app_d)",
        "refresh_tip": "Rescan project directory tree",
        "open_folder_tip": "Open a local project directory",
        "empty_root": "No project folder opened",
        "files_summary": "{files} files · {dirs} folders",
        "open_action": "Open",
        "new_file_prompt_title": "New File",
        "new_file_prompt_label": "Relative file path (e.g. chapters/ch4.tex):",
        "new_folder_prompt_title": "New Folder",
        "new_folder_prompt_label": "Relative folder path (e.g. appendices/app_d):",
        "open_folder_dialog_title": "Open Project Folder",
        "toggle_action": "Toggle Project Files Explorer",
    },
    "es": {
        "title": "Archivos del proyecto",
        "header": "ARCHIVOS DEL PROYECTO",
        "search_placeholder": "Filtrar archivos...",
        "new_file": "+ Archivo",
        "new_folder": "+ Carpeta",
        "refresh": "Actualizar",
        "open_folder": "Abrir carpeta",
        "new_file_tip": "Crear un archivo nuevo (admite rutas anidadas como chapters/ch4.tex)",
        "new_folder_tip": "Crear una carpeta nueva (admite rutas anidadas como appendices/app_d)",
        "refresh_tip": "Volver a escanear el árbol de archivos",
        "open_folder_tip": "Abrir una carpeta local de proyecto",
        "empty_root": "Ninguna carpeta abierta",
        "files_summary": "{files} archivos · {dirs} carpetas",
        "open_action": "Abrir",
        "new_file_prompt_title": "Nuevo archivo",
        "new_file_prompt_label": "Ruta relativa del archivo (ej. chapters/ch4.tex):",
        "new_folder_prompt_title": "Nueva carpeta",
        "new_folder_prompt_label": "Ruta relativa de la carpeta (ej. appendices/app_d):",
        "open_folder_dialog_title": "Abrir carpeta del proyecto",
        "toggle_action": "Mostrar/Ocultar explorador de archivos",
    },
    "fr": {
        "title": "Fichiers du projet",
        "header": "FICHIERS DU PROJET",
        "search_placeholder": "Filtrer les fichiers...",
        "new_file": "+ Fichier",
        "new_folder": "+ Dossier",
        "refresh": "Actualiser",
        "open_folder": "Ouvrir dossier",
        "new_file_tip": "Créer un fichier (chemins imbriqués pris en charge, ex. chapters/ch4.tex)",
        "new_folder_tip": "Créer un dossier (chemins imbriqués pris en charge, ex. appendices/app_d)",
        "refresh_tip": "Actualiser l'arborescence du projet",
        "open_folder_tip": "Ouvrir un dossier de projet local",
        "empty_root": "Aucun dossier ouvert",
        "files_summary": "{files} fichiers · {dirs} dossiers",
        "open_action": "Ouvrir",
        "new_file_prompt_title": "Nouveau fichier",
        "new_file_prompt_label": "Chemin relatif du fichier (ex. chapters/ch4.tex) :",
        "new_folder_prompt_title": "Nouveau dossier",
        "new_folder_prompt_label": "Chemin relatif du dossier (ex. appendices/app_d) :",
        "open_folder_dialog_title": "Ouvrir le dossier du projet",
        "toggle_action": "Afficher/Masquer l'explorateur de fichiers",
    },
    "de": {
        "title": "Projektdateien",
        "header": "PROJEKTDATEIEN",
        "search_placeholder": "Dateien filtern...",
        "new_file": "+ Datei",
        "new_folder": "+ Ordner",
        "refresh": "Aktualisieren",
        "open_folder": "Ordner öffnen",
        "new_file_tip": "Neue Datei erstellen (unterstützt verschachtelte Pfade wie chapters/ch4.tex)",
        "new_folder_tip": "Neuen Ordner erstellen (unterstützt verschachtelte Pfade wie appendices/app_d)",
        "refresh_tip": "Projektverzeichnis neu einlesen",
        "open_folder_tip": "Lokalen Projektordner öffnen",
        "empty_root": "Kein Projektordner geöffnet",
        "files_summary": "{files} Dateien · {dirs} Ordner",
        "open_action": "Öffnen",
        "new_file_prompt_title": "Neue Datei",
        "new_file_prompt_label": "Relativer Dateipfad (z. B. chapters/ch4.tex):",
        "new_folder_prompt_title": "Neuer Ordner",
        "new_folder_prompt_label": "Relativer Ordnerpfad (z. B. appendices/app_d):",
        "open_folder_dialog_title": "Projektordner öffnen",
        "toggle_action": "Projektdatei-Explorer ein-/ausblenden",
    },
    "ar": {
        "title": "ملفات المشروع",
        "header": "ملفات المشروع",
        "search_placeholder": "تصفية الملفات...",
        "new_file": "+ ملف",
        "new_folder": "+ مجلد",
        "refresh": "تحديث",
        "open_folder": "فتح مجلد",
        "new_file_tip": "إنشاء ملف جديد (يدعم المسارات المتداخلة مثل chapters/ch4.tex)",
        "new_folder_tip": "إنشاء مجلد جديد (يدعم المسارات المتداخلة مثل appendices/app_d)",
        "refresh_tip": "إعادة فحص شجرة ملفات المشروع",
        "open_folder_tip": "فتح مجلد مشروع محلي",
        "empty_root": "لم يتم فتح أي مجلد",
        "files_summary": "{files} ملفات · {dirs} مجلدات",
        "open_action": "فتح",
        "new_file_prompt_title": "ملف جديد",
        "new_file_prompt_label": "مسار الملف النسبي (مثال: chapters/ch4.tex):",
        "new_folder_prompt_title": "مجلد جديد",
        "new_folder_prompt_label": "مسار المجلد النسبي (مثال: appendices/app_d):",
        "open_folder_dialog_title": "فتح مجلد المشروع",
        "toggle_action": "إظهار/إخفاء مستكشف ملفات المشروع",
    },
    "he": {
        "title": "קבצי הפרויקט",
        "header": "קבצי הפרויקט",
        "search_placeholder": "סנן קבצים...",
        "new_file": "+ קובץ",
        "new_folder": "+ תיקייה",
        "refresh": "רענן",
        "open_folder": "פתח תיקייה",
        "new_file_tip": "צור קובץ חדש (תומך בנתיבים מקוננים כגון chapters/ch4.tex)",
        "new_folder_tip": "צור תיקייה חדשה (תומך בנתיבים מקוננים כגון appendices/app_d)",
        "refresh_tip": "סרוק מחדש את עץ הפרויקט",
        "open_folder_tip": "פתח תיקיית פרויקט מקומית",
        "empty_root": "לא נפתחה תיקיית פרויקט",
        "files_summary": "{files} קבצים · {dirs} תיקיות",
        "open_action": "פתח",
        "new_file_prompt_title": "קובץ חדש",
        "new_file_prompt_label": "נתיב קובץ יחסי (למשל chapters/ch4.tex):",
        "new_folder_prompt_title": "תיקייה חדשה",
        "new_folder_prompt_label": "נתיב תיקייה יחסי (למשל appendices/app_d):",
        "open_folder_dialog_title": "פתח תיקיית פרויקט",
        "toggle_action": "הצג/הסתר סייר קבצי פרויקט",
    },
}


class PathTraversalError(SecurityError, ValueError):
    """Raised when a relative path or symlink attempts to escape `project_root`."""


def route_for_extension(path: Union[str, os.PathLike]) -> str:
    """Map a file path or extension cleanly to one of Multi-Writer's 9 studio routes."""
    if not path:
        return "unknown"
    raw = os.fspath(path)
    if not isinstance(raw, str):
        raw = str(raw)
    ext = Path(raw).suffix.lower()
    if not ext and raw.startswith(".") and "/" not in raw and "\\" not in raw:
        ext = raw.lower()
    return EXTENSION_ROUTES.get(ext, "unknown")


def badge_for_extension(path: Union[str, os.PathLike]) -> str:
    """Return a crisp uppercase badge label (e.g. TEX, MD, DOCX, CSV, SQL, BIB, SVG, PY, IPYNB, MMD)."""
    if not path:
        return "FILE"
    raw = os.fspath(path)
    if not isinstance(raw, str):
        raw = str(raw)
    ext = Path(raw).suffix.lower()
    if ext in FILE_TYPE_BADGES:
        return FILE_TYPE_BADGES[ext]
    if ext and len(ext) > 1:
        cleaned = "".join(ch for ch in ext[1:] if ch.isalnum())
        if cleaned:
            return cleaned[:5].upper()
    return "FILE"


def resolve_safe_path(
    project_root: Union[str, os.PathLike],
    relative_path: Union[str, os.PathLike],
    *,
    allow_root: bool = False,
) -> Path:
    """
    Resolve `relative_path` strictly inside `project_root` using `Path.resolve()`
    and `Path.is_relative_to()`, rejecting traversal (`..`), absolute paths,
    NUL bytes, drive-prefixed paths, and symlink escapes.
    """
    if project_root is None or not str(project_root).strip():
        raise PathTraversalError("Project root directory is not configured.")
    if relative_path is None:
        raise PathTraversalError("Target path must not be None.")

    raw_rel = str(os.fspath(relative_path)).strip()
    if not raw_rel:
        if allow_root:
            return Path(project_root).resolve(strict=False)
        raise PathTraversalError("Target path must not be empty.")
    if "\x00" in raw_rel:
        raise PathTraversalError("NUL byte detected in target path.")

    normalized = raw_rel.replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("~"):
        raise PathTraversalError(f"Absolute or home-prefixed path rejected: {raw_rel!r}")

    parts = [seg for seg in normalized.split("/") if seg not in ("", ".")]
    if not parts:
        if allow_root:
            return Path(project_root).resolve(strict=False)
        raise PathTraversalError(f"Target path resolves to root without a filename: {raw_rel!r}")

    for seg in parts:
        if seg == "..":
            raise PathTraversalError(f"Parent traversal ('..') rejected: {raw_rel!r}")
        if ":" in seg:
            raise PathTraversalError(f"Drive or stream specifier rejected: {raw_rel!r}")

    root_resolved = Path(project_root).resolve(strict=False)
    candidate_unres = root_resolved.joinpath(*parts)

    # Walk every existing ancestor to verify no intermediate symlink escapes root
    walk_cursor = root_resolved
    for seg in parts:
        walk_cursor = walk_cursor / seg
        if walk_cursor.exists() or walk_cursor.is_symlink():
            step_resolved = walk_cursor.resolve(strict=False)
            if not step_resolved.is_relative_to(root_resolved):
                raise PathTraversalError(
                    f"Symlink escape outside project root rejected: {raw_rel!r}"
                )

    candidate_resolved = candidate_unres.resolve(strict=False)
    if not candidate_resolved.is_relative_to(root_resolved):
        raise PathTraversalError(
            f"Path escapes project root {str(root_resolved)!r}: {raw_rel!r}"
        )
    if not allow_root and candidate_resolved == root_resolved:
        raise PathTraversalError(f"Target path cannot equal project root: {raw_rel!r}")
    return candidate_resolved


def is_within_root(
    project_root: Union[str, os.PathLike],
    candidate: Union[str, os.PathLike],
) -> bool:
    """Return True iff `candidate.resolve()` lies strictly inside `project_root.resolve()`."""
    try:
        root_resolved = Path(project_root).resolve(strict=False)
        cand_resolved = Path(candidate).resolve(strict=False)
        return cand_resolved.is_relative_to(root_resolved)
    except (OSError, ValueError, RuntimeError) as exc:
        log_suppressed(_logger, f"Failed verifying containment for {candidate!r}", exc)
        return False


def scan_project_tree(
    project_root: Union[str, os.PathLike],
    *,
    noise_dirs: FrozenSet[str] = NOISE_DIRS,
    max_depth: int = 32,
) -> Dict[str, Any]:
    """
    Recursively scan `project_root` into a nested dictionary hierarchy:
      - Directories first, then files; alphabetical case-insensitively at every level.
      - Skips `noise_dirs` (`.git`, `__pycache__`, `.venv`, etc.).
      - Rejects symlinks pointing outside `project_root` via `resolve()/is_relative_to()`
        and breaks symlink directory cycles safely.
    """
    root_path = Path(project_root).resolve(strict=False)
    if not root_path.is_dir():
        return {
            "root": str(root_path),
            "name": root_path.name or str(root_path),
            "children": [],
            "total_dirs": 0,
            "total_files": 0,
        }

    visited_dirs: Set[Path] = {root_path}
    totals = {"dirs": 0, "files": 0}

    def _scan_dir(current_dir: Path, depth: int) -> Tuple[List[Dict[str, Any]], int]:
        if depth > max_depth:
            return [], 0

        dir_entries: List[Tuple[str, Path, Path]] = []
        file_entries: List[Tuple[str, Path, Path]] = []

        try:
            with os.scandir(current_dir) as it:
                for entry in it:
                    name = entry.name
                    raw_entry_path = Path(entry.path)
                    try:
                        resolved_entry = raw_entry_path.resolve(strict=False)
                    except (OSError, RuntimeError) as exc:
                        log_suppressed(_logger, f"Could not resolve entry {entry.path!r}", exc)
                        continue

                    if not resolved_entry.is_relative_to(root_path):
                        _logger.debug(
                            "Skipped symlink escaping project root: %s -> %s",
                            raw_entry_path,
                            resolved_entry,
                        )
                        continue

                    try:
                        is_dir = entry.is_dir(follow_symlinks=True)
                    except OSError as exc:
                        log_suppressed(_logger, f"Failed stat on {entry.path!r}", exc)
                        continue

                    if is_dir:
                        if name in noise_dirs:
                            continue
                        if resolved_entry in visited_dirs:
                            continue
                        dir_entries.append((name, raw_entry_path, resolved_entry))
                    else:
                        if resolved_entry.exists():
                            file_entries.append((name, raw_entry_path, resolved_entry))
        except OSError as exc:
            log_suppressed(_logger, f"Failed scanning directory {str(current_dir)!r}", exc)
            return [], 0

        # Directories first (alphabetical), then files (alphabetical)
        dir_entries.sort(key=lambda item: (item[0].lower(), item[0]))
        file_entries.sort(key=lambda item: (item[0].lower(), item[0]))

        nodes: List[Dict[str, Any]] = []
        subtree_files = 0

        for name, raw_p, resolved_p in dir_entries:
            visited_dirs.add(resolved_p)
            totals["dirs"] += 1
            children, sub_files = _scan_dir(resolved_p, depth + 1)
            rel_posix = raw_p.relative_to(root_path).as_posix() if raw_p.is_relative_to(root_path) else resolved_p.relative_to(root_path).as_posix()
            subtree_files += sub_files
            nodes.append(
                {
                    "name": name,
                    "rel_path": rel_posix,
                    "abs_path": str(resolved_p),
                    "is_dir": True,
                    "children": children,
                    "child_count": len(children),
                    "file_count": sub_files,
                    "badge": "",
                    "route": "",
                }
            )

        for name, raw_p, resolved_p in file_entries:
            totals["files"] += 1
            subtree_files += 1
            rel_posix = raw_p.relative_to(root_path).as_posix() if raw_p.is_relative_to(root_path) else resolved_p.relative_to(root_path).as_posix()
            nodes.append(
                {
                    "name": name,
                    "rel_path": rel_posix,
                    "abs_path": str(resolved_p),
                    "is_dir": False,
                    "children": [],
                    "child_count": 0,
                    "file_count": 1,
                    "badge": badge_for_extension(name),
                    "route": route_for_extension(name),
                }
            )

        return nodes, subtree_files

    children, _ = _scan_dir(root_path, 0)
    return {
        "root": str(root_path),
        "name": root_path.name or str(root_path),
        "children": children,
        "total_dirs": totals["dirs"],
        "total_files": totals["files"],
    }


# ---------------------------------------------------------------------------
# PySide6-First Qt Widget Binding + Complete Headless Fallbacks
# ---------------------------------------------------------------------------

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QWidget = QtWidgets.QWidget
    QDockWidget = QtWidgets.QDockWidget
    QFrame = QtWidgets.QFrame
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QLineEdit = QtWidgets.QLineEdit
    QPushButton = QtWidgets.QPushButton
    QTreeWidget = QtWidgets.QTreeWidget
    QTreeWidgetItem = QtWidgets.QTreeWidgetItem
    QAbstractItemView = QtWidgets.QAbstractItemView
    QHeaderView = QtWidgets.QHeaderView
    QMenu = QtWidgets.QMenu
    QFileDialog = QtWidgets.QFileDialog
    QInputDialog = QtWidgets.QInputDialog
    QMessageBox = QtWidgets.QMessageBox
    QAction = getattr(QtGui, "QAction", None) or getattr(QtWidgets, "QAction")
    QKeySequence = QtGui.QKeySequence
    QColor = QtGui.QColor
    QBrush = QtGui.QBrush
    QFont = QtGui.QFont
    Qt = QtCore.Qt
    QEvent = QtCore.QEvent
else:
    class _HeadlessSignal:
        def __init__(self) -> None:
            self._cbs: List[Callable[..., Any]] = []

        def connect(self, cb: Callable[..., Any]) -> None:
            if callable(cb) and cb not in self._cbs:
                self._cbs.append(cb)

        def disconnect(self, cb: Optional[Callable[..., Any]] = None) -> None:
            if cb is None:
                self._cbs.clear()
            elif cb in self._cbs:
                self._cbs.remove(cb)

        def emit(self, *args: Any, **kwargs: Any) -> None:
            for cb in list(self._cbs):
                cb(*args, **kwargs)

    class _BaseWidget:
        def __init__(self, parent: Any = None, *a: Any, **k: Any) -> None:
            self._parent = parent
            self._children: List[Any] = []
            self._object_name: str = ""
            self._stylesheet: str = ""
            self._visible: bool = True
            self._enabled: bool = True
            self._tooltip: str = ""
            self._props: Dict[str, Any] = {}
            self._layout_direction: Any = Qt.LayoutDirection.LeftToRight
            self._event_filters: List[Any] = []
            if parent is not None and hasattr(parent, "_children") and isinstance(parent._children, list):
                parent._children.append(self)

        def parent(self) -> Any:
            return self._parent

        def children(self) -> List[Any]:
            return list(self._children)

        def setObjectName(self, name: str) -> None:
            self._object_name = str(name)

        def objectName(self) -> str:
            return self._object_name

        def setStyleSheet(self, qss: str) -> None:
            self._stylesheet = str(qss)

        def styleSheet(self) -> str:
            return self._stylesheet

        def setVisible(self, vis: bool) -> None:
            self._visible = bool(vis)

        def isVisible(self) -> bool:
            return self._visible

        def isHidden(self) -> bool:
            return not self._visible

        def show(self) -> None:
            self.setVisible(True)

        def hide(self) -> None:
            self.setVisible(False)

        def raise_(self) -> None:
            self._raised = True

        def setEnabled(self, enabled: bool) -> None:
            self._enabled = bool(enabled)

        def isEnabled(self) -> bool:
            return self._enabled

        def setToolTip(self, tip: str) -> None:
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

        def setProperty(self, name: str, val: Any) -> None:
            self._props[str(name)] = val

        def property(self, name: str) -> Any:
            return self._props.get(str(name))

        def setMinimumWidth(self, w: int) -> None:
            self._min_width = int(w)

        def setMaximumWidth(self, w: int) -> None:
            self._max_width = int(w)

        def setContentsMargins(self, *args: int) -> None:
            self._margins = args

        def setLayoutDirection(self, direction: Any) -> None:
            self._layout_direction = direction

        def layoutDirection(self) -> Any:
            return self._layout_direction

        def installEventFilter(self, flt: Any) -> None:
            if flt not in self._event_filters:
                self._event_filters.append(flt)

        def setFocus(self) -> None:
            self._focused = True

        def close(self) -> bool:
            self._visible = False
            return True

    class QWidget(_BaseWidget):
        pass

    class QFrame(_BaseWidget):
        pass

    class QAction:
        def __init__(self, text: str = "", parent: Any = None) -> None:
            self._text = str(text)
            self._parent = parent
            self._checkable = False
            self._checked = False
            self._enabled = True
            self._shortcut: Any = None
            self._tooltip = ""
            self.triggered = _HeadlessSignal()
            self.toggled = _HeadlessSignal()

        def text(self) -> str:
            return self._text

        def setText(self, text: str) -> None:
            self._text = str(text)

        def setCheckable(self, val: bool) -> None:
            self._checkable = bool(val)

        def isCheckable(self) -> bool:
            return self._checkable

        def setChecked(self, val: bool) -> None:
            self._checked = bool(val)

        def isChecked(self) -> bool:
            return self._checked

        def setShortcut(self, sc: Any) -> None:
            self._shortcut = sc

        def shortcut(self) -> Any:
            return self._shortcut

        def setToolTip(self, tip: str) -> None:
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

        def trigger(self) -> None:
            if self._checkable:
                self._checked = not self._checked
                self.toggled.emit(self._checked)
            self.triggered.emit(self._checked)

    class QDockWidget(_BaseWidget):
        def __init__(self, title: str = "", parent: Any = None) -> None:
            super().__init__(parent)
            self._title = str(title)
            self._widget: Any = None
            self._allowed_areas: Any = Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
            self._features: Any = 0
            self.visibilityChanged = _HeadlessSignal()
            self._toggle_action = QAction(self._title or "Dock", self)
            self._toggle_action.setCheckable(True)
            self._toggle_action.setChecked(True)
            self._toggle_action.triggered.connect(lambda checked=False: self.setVisible(bool(checked)))

        def setWindowTitle(self, title: str) -> None:
            self._title = str(title)
            self._toggle_action.setText(self._title)

        def windowTitle(self) -> str:
            return self._title

        def setWidget(self, w: Any) -> None:
            self._widget = w

        def widget(self) -> Any:
            return self._widget

        def setAllowedAreas(self, areas: Any) -> None:
            self._allowed_areas = areas

        def allowedAreas(self) -> Any:
            return self._allowed_areas

        def setFeatures(self, features: Any) -> None:
            self._features = features

        def setVisible(self, vis: bool) -> None:
            new_vis = bool(vis)
            changed = new_vis != self._visible
            self._visible = new_vis
            self._toggle_action.setChecked(new_vis)
            if changed:
                self.visibilityChanged.emit(new_vis)

        def toggleViewAction(self) -> QAction:
            return self._toggle_action

    class QVBoxLayout:
        def __init__(self, parent: Any = None) -> None:
            self._parent = parent
            self._items: List[Any] = []

        def setContentsMargins(self, *args: int) -> None:
            self._margins = args

        def setSpacing(self, spacing: int) -> None:
            self._spacing = int(spacing)

        def addWidget(self, w: Any, *args: Any) -> None:
            self._items.append(w)

        def addLayout(self, lay: Any, *args: Any) -> None:
            self._items.append(lay)

        def addStretch(self, stretch: int = 0) -> None:
            self._items.append(("stretch", stretch))

    class QHBoxLayout(QVBoxLayout):
        pass

    class QLabel(_BaseWidget):
        def __init__(self, text: str = "", parent: Any = None) -> None:
            super().__init__(parent)
            self._text = str(text)

        def setText(self, text: str) -> None:
            self._text = str(text)

        def text(self) -> str:
            return self._text

    class QLineEdit(_BaseWidget):
        class EchoMode:
            Normal = 0
            Password = 2

        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self._text = ""
            self._placeholder = ""
            self._clear_btn = False
            self.textChanged = _HeadlessSignal()
            self.returnPressed = _HeadlessSignal()

        def setText(self, text: str) -> None:
            new_t = str(text)
            if new_t != self._text:
                self._text = new_t
                self.textChanged.emit(self._text)

        def text(self) -> str:
            return self._text

        def clear(self) -> None:
            self.setText("")

        def setPlaceholderText(self, text: str) -> None:
            self._placeholder = str(text)

        def placeholderText(self) -> str:
            return self._placeholder

        def setClearButtonEnabled(self, enabled: bool) -> None:
            self._clear_btn = bool(enabled)

    class QPushButton(_BaseWidget):
        def __init__(self, text: str = "", parent: Any = None) -> None:
            super().__init__(parent)
            self._text = str(text)
            self.clicked = _HeadlessSignal()

        def setText(self, text: str) -> None:
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def click(self) -> None:
            self.clicked.emit(False)

    class QTreeWidgetItem:
        def __init__(self, strings: Optional[List[str]] = None) -> None:
            self._text: Dict[int, str] = {}
            self._data: Dict[Tuple[int, Any], Any] = {}
            self._tooltips: Dict[int, str] = {}
            self._children: List["QTreeWidgetItem"] = []
            self._parent: Optional["QTreeWidgetItem"] = None
            self._hidden: bool = False
            self._expanded: bool = False
            self._selected: bool = False
            if strings:
                for col, val in enumerate(strings):
                    self._text[col] = str(val)

        def setText(self, col: int, text: str) -> None:
            self._text[int(col)] = str(text)

        def text(self, col: int = 0) -> str:
            return self._text.get(int(col), "")

        def setData(self, col: int, role: Any, val: Any) -> None:
            self._data[(int(col), role)] = val

        def data(self, col: int, role: Any) -> Any:
            return self._data.get((int(col), role))

        def setToolTip(self, col: int, tip: str) -> None:
            self._tooltips[int(col)] = str(tip)

        def toolTip(self, col: int = 0) -> str:
            return self._tooltips.get(int(col), "")

        def setForeground(self, col: int, brush: Any) -> None:
            self._data[(int(col), "fg")] = brush

        def setTextAlignment(self, col: int, alignment: Any) -> None:
            self._data[(int(col), "align")] = alignment

        def setFont(self, col: int, font: Any) -> None:
            self._data[(int(col), "font")] = font

        def addChild(self, child: "QTreeWidgetItem") -> None:
            child._parent = self
            self._children.append(child)

        def childCount(self) -> int:
            return len(self._children)

        def child(self, idx: int) -> "QTreeWidgetItem":
            return self._children[idx]

        def parent(self) -> Optional["QTreeWidgetItem"]:
            return self._parent

        def setHidden(self, hidden: bool) -> None:
            self._hidden = bool(hidden)

        def isHidden(self) -> bool:
            return self._hidden

        def setExpanded(self, expanded: bool) -> None:
            self._expanded = bool(expanded)

        def isExpanded(self) -> bool:
            return self._expanded

        def setSelected(self, selected: bool) -> None:
            self._selected = bool(selected)

        def isSelected(self) -> bool:
            return self._selected

    class _HeadlessHeader:
        def setStretchLastSection(self, val: bool) -> None:
            self._stretch = bool(val)

        def setSectionResizeMode(self, *args: Any) -> None:
            self._modes = args

    class QTreeWidget(_BaseWidget):
        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self._top_items: List[QTreeWidgetItem] = []
            self._current: Optional[QTreeWidgetItem] = None
            self._column_count = 1
            self._header_labels: List[str] = []
            self._header_hidden = False
            self._header = _HeadlessHeader()
            self.itemClicked = _HeadlessSignal()
            self.itemDoubleClicked = _HeadlessSignal()
            self.itemActivated = _HeadlessSignal()
            self.currentItemChanged = _HeadlessSignal()
            self.customContextMenuRequested = _HeadlessSignal()

        def setColumnCount(self, n: int) -> None:
            self._column_count = int(n)

        def columnCount(self) -> int:
            return self._column_count

        def setHeaderLabels(self, labels: List[str]) -> None:
            self._header_labels = [str(x) for x in labels]

        def setHeaderHidden(self, hidden: bool) -> None:
            self._header_hidden = bool(hidden)

        def header(self) -> _HeadlessHeader:
            return self._header

        def setIndentation(self, indent: int) -> None:
            self._indentation = int(indent)

        def setAnimated(self, val: bool) -> None:
            self._animated = bool(val)

        def setUniformRowHeights(self, val: bool) -> None:
            self._uniform = bool(val)

        def setRootIsDecorated(self, val: bool) -> None:
            self._decorated = bool(val)

        def setSelectionMode(self, mode: Any) -> None:
            self._selection_mode = mode

        def setContextMenuPolicy(self, policy: Any) -> None:
            self._ctx_policy = policy

        def clear(self) -> None:
            self._top_items.clear()
            self._current = None

        def addTopLevelItem(self, item: QTreeWidgetItem) -> None:
            self._top_items.append(item)

        def topLevelItemCount(self) -> int:
            return len(self._top_items)

        def topLevelItem(self, idx: int) -> Optional[QTreeWidgetItem]:
            if 0 <= idx < len(self._top_items):
                return self._top_items[idx]
            return None

        def currentItem(self) -> Optional[QTreeWidgetItem]:
            return self._current

        def setCurrentItem(self, item: Optional[QTreeWidgetItem]) -> None:
            prev = self._current
            self._current = item
            if item is not None:
                item.setSelected(True)
            self.currentItemChanged.emit(item, prev)

        def expandAll(self) -> None:
            def _exp(node: QTreeWidgetItem) -> None:
                node.setExpanded(True)
                for i in range(node.childCount()):
                    _exp(node.child(i))

            for top in self._top_items:
                _exp(top)

        def collapseAll(self) -> None:
            def _col(node: QTreeWidgetItem) -> None:
                node.setExpanded(False)
                for i in range(node.childCount()):
                    _col(node.child(i))

            for top in self._top_items:
                _col(top)

        def itemAt(self, _pos: Any) -> Optional[QTreeWidgetItem]:
            return self._current

        def viewport(self) -> Any:
            return self

        def mapToGlobal(self, pos: Any) -> Any:
            return pos

    class QAbstractItemView:
        class SelectionMode:
            SingleSelection = 1

    class QHeaderView:
        class ResizeMode:
            Stretch = 1
            ResizeToContents = 3

    class QMenu:
        def __init__(self, title: str = "", parent: Any = None) -> None:
            self._title = str(title)
            self._actions: List[QAction] = []

        def addAction(self, text_or_act: Any) -> QAction:
            act = text_or_act if isinstance(text_or_act, QAction) else QAction(str(text_or_act), self)
            self._actions.append(act)
            return act

        def addSeparator(self) -> None:
            self._actions.append(QAction("---", self))

        def exec(self, *args: Any) -> None:
            return None

    class QFileDialog:
        @staticmethod
        def getExistingDirectory(*args: Any, **kwargs: Any) -> str:
            return ""

    class QInputDialog:
        @staticmethod
        def getText(*args: Any, **kwargs: Any) -> Tuple[str, bool]:
            return ("", False)

    class QMessageBox:
        @staticmethod
        def warning(*args: Any, **kwargs: Any) -> None:
            return None

        @staticmethod
        def information(*args: Any, **kwargs: Any) -> None:
            return None

    class QKeySequence:
        def __init__(self, seq: str = "") -> None:
            self._seq = str(seq)

        def toString(self) -> str:
            return self._seq

    class QColor:
        def __init__(self, val: str = "") -> None:
            self._val = str(val)

    class QBrush:
        def __init__(self, color: Any = None) -> None:
            self._color = color

    class QFont:
        def __init__(self, family: str = "", point_size: int = 9) -> None:
            self._family = family
            self._point_size = point_size
            self._bold = False

        def setBold(self, val: bool) -> None:
            self._bold = bool(val)

    class QEvent:
        class Type:
            KeyPress = 6

    class Qt:
        class DockWidgetArea:
            LeftDockWidgetArea = 1
            RightDockWidgetArea = 2

        class LayoutDirection:
            LeftToRight = 0
            RightToLeft = 1

        class AlignmentFlag:
            AlignRight = 2
            AlignVCenter = 128

        class ItemDataRole:
            UserRole = 256

        class ContextMenuPolicy:
            CustomContextMenu = 3

        class Key:
            Key_Return = 0x01000004
            Key_Enter = 0x01000005


# Custom tree item data roles (PySide6 Enum-safe: use .value when Qt.ItemDataRole is an Enum)
_RAW_USER_ROLE = Qt.ItemDataRole.UserRole
_BASE_USER_ROLE = int(getattr(_RAW_USER_ROLE, "value", _RAW_USER_ROLE))
ROLE_ABS_PATH = _BASE_USER_ROLE
ROLE_REL_PATH = _BASE_USER_ROLE + 1
ROLE_IS_DIR = _BASE_USER_ROLE + 2
ROLE_ROUTE = _BASE_USER_ROLE + 3
ROLE_BADGE = _BASE_USER_ROLE + 4


def _resolve_explorer_locale(locale: Optional[str] = None) -> str:
    """Resolve an optional locale code to one of Multi-Writer's 6 built-in locales."""
    raw = locale
    if not raw:
        try:
            from ..core.i18n import get_locale

            raw = get_locale()
        except Exception as exc:
            log_suppressed(_logger, "Failed reading active i18n locale; defaulting to 'en'", exc)
            raw = "en"
    code = str(raw or "en").strip().lower().replace("_", "-").split("-")[0]
    return code if code in EXPLORER_I18N else "en"


def _badge_color_for_route(route: str, tokens: Dict[str, str], is_dark: bool) -> str:
    """Return a high-contrast editorial color for a file-type badge in the active theme."""
    if is_dark:
        palette = {
            "latex": "#6ca0f4",
            "markdown": "#8ab4f8",
            "word": "#7aa8f7",
            "datastudio": "#34c78e",
            "sql": "#e5a93c",
            "references": "#c694f5",
            "notebook": "#f29d52",
            "preview": "#56c7d9",
            "code": "#a9b7c6",
        }
    else:
        palette = {
            "latex": tokens["accent"],
            "markdown": "#3b6ba5",
            "word": "#255799",
            "datastudio": tokens["success"],
            "sql": tokens["warning"],
            "references": "#7a44a8",
            "notebook": "#b85c1b",
            "preview": "#1d7a8c",
            "code": tokens["text_muted"],
        }
    return palette.get(route, tokens["text_muted"])


# ---------------------------------------------------------------------------
# ProjectFileExplorerWidget
# ---------------------------------------------------------------------------

class ProjectFileExplorerWidget(QWidget):
    """Overleaf / VS Code-style nested physical directory tree & project file browser."""

    file_activated = pyqtSignal(str)
    project_root_changed = pyqtSignal(str)
    file_created = pyqtSignal(str)
    folder_created = pyqtSignal(str)
    status_message = pyqtSignal(str)

    def __init__(
        self,
        project_root: Optional[Union[str, os.PathLike]] = None,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ProjectFileExplorerWidget")
        self._project_root: Optional[Path] = None
        self._theme_mode: str = "light"
        self._locale: str = "en"
        self._last_scan: Dict[str, Any] = {"root": "", "name": "", "children": [], "total_dirs": 0, "total_files": 0}
        self._items_by_rel_path: Dict[str, QTreeWidgetItem] = {}
        self._last_dblclick_item_id: Optional[int] = None
        self._last_dblclick_ts: float = 0.0

        self._build_ui()
        self.apply_theme("light")
        self.retranslate_ui("en")

        if project_root is not None:
            candidate = Path(project_root)
            if candidate.is_dir():
                self.set_project_root(candidate)

        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to ProjectFileExplorerWidget", exc)

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(6, 6, 6, 6)
        root_layout.setSpacing(6)

        # Header row: title + file/folder count summary
        header_row = QHBoxLayout()
        header_row.setContentsMargins(2, 0, 2, 0)
        header_row.setSpacing(6)
        self.lbl_header = QLabel("PROJECT FILES", self)
        self.lbl_header.setObjectName("ProjectExplorerHeaderLabel")
        self.lbl_count = QLabel("0 files · 0 folders", self)
        self.lbl_count.setObjectName("ProjectExplorerCountLabel")
        header_row.addWidget(self.lbl_header, 1)
        header_row.addWidget(self.lbl_count)
        root_layout.addLayout(header_row)

        # Active root folder indicator
        self.lbl_root_path = QLabel("No project folder opened", self)
        self.lbl_root_path.setObjectName("ProjectExplorerRootLabel")
        root_layout.addWidget(self.lbl_root_path)

        # Interactive toolbar: + File, + Folder, Refresh, Open Folder
        toolbar_row = QHBoxLayout()
        toolbar_row.setContentsMargins(0, 0, 0, 0)
        toolbar_row.setSpacing(4)

        self.btn_new_file = QPushButton("+ File", self)
        self.btn_new_file.setObjectName("ProjectExplorerNewFileBtn")
        self.btn_new_file.clicked.connect(self._on_new_file_clicked)

        self.btn_new_folder = QPushButton("+ Folder", self)
        self.btn_new_folder.setObjectName("ProjectExplorerNewFolderBtn")
        self.btn_new_folder.clicked.connect(self._on_new_folder_clicked)

        self.btn_refresh = QPushButton("Refresh", self)
        self.btn_refresh.setObjectName("ProjectExplorerRefreshBtn")
        self.btn_refresh.clicked.connect(self._on_refresh_clicked)

        self.btn_open_folder = QPushButton("Open Folder", self)
        self.btn_open_folder.setObjectName("ProjectExplorerOpenFolderBtn")
        self.btn_open_folder.clicked.connect(self._on_open_folder_clicked)

        toolbar_row.addWidget(self.btn_new_file)
        toolbar_row.addWidget(self.btn_new_folder)
        toolbar_row.addWidget(self.btn_refresh)
        toolbar_row.addWidget(self.btn_open_folder)
        root_layout.addLayout(toolbar_row)

        # Live recursive search filter
        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("ProjectExplorerSearchEdit")
        self.search_input.setPlaceholderText("Filter files...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._on_search_text_changed)
        root_layout.addWidget(self.search_input)

        # Collapsible nested directory tree (Col 0: Name / folder count, Col 1: File-type badge)
        self.tree = QTreeWidget(self)
        self.tree.setObjectName("ProjectExplorerTree")
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Name", "Type"])
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAnimated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hdr = self.tree.header()
        if hdr is not None:
            hdr.setStretchLastSection(False)
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)

        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.itemActivated.connect(self._on_item_activated)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        if QT_AVAILABLE:
            self.tree.installEventFilter(self)

        root_layout.addWidget(self.tree, 1)

    # ------------------------------------------------------------------
    # Project Root Management & Recursive Tree Rendering
    # ------------------------------------------------------------------

    def project_root(self) -> Optional[Path]:
        """Return the resolved `Path` of the active project root, or `None`."""
        return self._project_root

    def set_project_root(self, root_dir: Union[str, os.PathLike]) -> Path:
        """Bind the explorer to `root_dir`, scan the directory hierarchy, and populate the tree."""
        if root_dir is None or not str(root_dir).strip():
            raise ValueError("Project root directory cannot be empty.")
        resolved = Path(root_dir).resolve(strict=False)
        if not resolved.is_dir():
            raise FileNotFoundError(f"Project root directory does not exist: {str(resolved)!r}")

        changed = self._project_root != resolved
        self._project_root = resolved
        self._update_root_label()
        self.refresh()
        if changed:
            self.project_root_changed.emit(str(resolved))
        return resolved

    def _update_root_label(self) -> None:
        strings = EXPLORER_I18N.get(self._locale, EXPLORER_I18N["en"])
        if self._project_root is None:
            self.lbl_root_path.setText(strings["empty_root"])
            self.lbl_root_path.setToolTip("")
        else:
            self.lbl_root_path.setText(f"📂 {self._project_root.name or str(self._project_root)}")
            self.lbl_root_path.setToolTip(str(self._project_root))

    def _update_count_label(self) -> None:
        strings = EXPLORER_I18N.get(self._locale, EXPLORER_I18N["en"])
        files_n = int(self._last_scan.get("total_files", 0))
        dirs_n = int(self._last_scan.get("total_dirs", 0))
        self.lbl_count.setText(strings["files_summary"].format(files=files_n, dirs=dirs_n))

    def refresh(self) -> Dict[str, int]:
        """Rescan `project_root` from disk and rebuild the collapsible directory tree."""
        self.tree.clear()
        self._items_by_rel_path.clear()

        if self._project_root is None or not self._project_root.is_dir():
            self._last_scan = {"root": "", "name": "", "children": [], "total_dirs": 0, "total_files": 0}
            self._update_root_label()
            self._update_count_label()
            return {"dirs": 0, "files": 0}

        self._last_scan = scan_project_tree(self._project_root)
        tok = get_theme_tokens(dark=(self._theme_mode == "dark"), mode=self._theme_mode)
        is_dark = self._theme_mode == "dark"

        badge_font: Any = None
        if QT_AVAILABLE:
            badge_font = QFont("monospace", 8)
            badge_font.setBold(True)

        def _populate(nodes: List[Dict[str, Any]], parent_item: Optional[QTreeWidgetItem], depth: int) -> None:
            for node in nodes:
                is_dir = bool(node["is_dir"])
                rel_path = str(node["rel_path"])
                abs_path = str(node["abs_path"])
                name = str(node["name"])
                if is_dir:
                    child_count = int(node["child_count"])
                    file_count = int(node["file_count"])
                    item = QTreeWidgetItem([f"📁 {name} ({child_count})", ""])
                    item.setToolTip(0, f"{rel_path}/ — {child_count} item(s), {file_count} file(s)")
                    item.setData(0, ROLE_ABS_PATH, abs_path)
                    item.setData(0, ROLE_REL_PATH, rel_path)
                    item.setData(0, ROLE_IS_DIR, True)
                    item.setData(0, ROLE_ROUTE, "")
                    item.setData(0, ROLE_BADGE, "")
                    if parent_item is None:
                        self.tree.addTopLevelItem(item)
                    else:
                        parent_item.addChild(item)
                    self._items_by_rel_path[rel_path] = item
                    _populate(node["children"], item, depth + 1)
                    # Expand top-level directories by default for immediate thesis/project visibility
                    item.setExpanded(depth == 0)
                else:
                    badge = str(node["badge"])
                    route = str(node["route"])
                    item = QTreeWidgetItem([name, badge])
                    item.setToolTip(0, f"{rel_path} [{badge}] → {route}")
                    item.setToolTip(1, f"Route: {route}")
                    item.setData(0, ROLE_ABS_PATH, abs_path)
                    item.setData(0, ROLE_REL_PATH, rel_path)
                    item.setData(0, ROLE_IS_DIR, False)
                    item.setData(0, ROLE_ROUTE, route)
                    item.setData(0, ROLE_BADGE, badge)
                    if QT_AVAILABLE:
                        item.setTextAlignment(
                            1,
                            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        )
                        color_hex = _badge_color_for_route(route, tok, is_dark)
                        item.setForeground(1, QBrush(QColor(color_hex)))
                        if badge_font is not None:
                            item.setFont(1, badge_font)
                    if parent_item is None:
                        self.tree.addTopLevelItem(item)
                    else:
                        parent_item.addChild(item)
                    self._items_by_rel_path[rel_path] = item

        _populate(self._last_scan["children"], None, 0)
        self._update_root_label()
        self._update_count_label()

        active_query = self.search_input.text().strip()
        if active_query:
            self.apply_search_filter(active_query)

        return {
            "dirs": int(self._last_scan["total_dirs"]),
            "files": int(self._last_scan["total_files"]),
        }

    # ------------------------------------------------------------------
    # Live Recursive Search Filter
    # ------------------------------------------------------------------

    def _on_search_text_changed(self, text: str) -> None:
        self.apply_search_filter(text)

    def apply_search_filter(self, query: str) -> int:
        """
        Recursively filter the tree by `query` (case-insensitive substring match
        on filename, relative path, or file badge).
          - Hides non-matching leaves and empty/non-matching directories.
          - Auto-expands every directory branch containing at least one match.
        Returns the count of visible matching files.
        """
        q = str(query or "").strip().lower()
        visible_files = 0

        def _filter_node(item: QTreeWidgetItem, depth: int) -> bool:
            nonlocal visible_files
            is_dir = bool(item.data(0, ROLE_IS_DIR))
            rel_path = str(item.data(0, ROLE_REL_PATH) or "")
            badge = str(item.data(0, ROLE_BADGE) or "")
            label = str(item.text(0) or "")

            if not q:
                item.setHidden(False)
                if is_dir:
                    for i in range(item.childCount()):
                        _filter_node(item.child(i), depth + 1)
                    item.setExpanded(depth == 0)
                else:
                    visible_files += 1
                return True

            if is_dir:
                any_child_visible = False
                for i in range(item.childCount()):
                    if _filter_node(item.child(i), depth + 1):
                        any_child_visible = True
                item.setHidden(not any_child_visible)
                if any_child_visible:
                    item.setExpanded(True)
                return any_child_visible

            haystack = f"{label.lower()} {rel_path.lower()} {badge.lower()}"
            matched = q in haystack
            item.setHidden(not matched)
            if matched:
                visible_files += 1
            return matched

        for idx in range(self.tree.topLevelItemCount()):
            top_item = self.tree.topLevelItem(idx)
            if top_item is not None:
                _filter_node(top_item, 0)

        return visible_files

    filter_tree = apply_search_filter

    # ------------------------------------------------------------------
    # Safe File & Directory Creation (Zero Traversal / Symlink Escape)
    # ------------------------------------------------------------------

    def create_file(
        self,
        rel_path: Union[str, os.PathLike],
        content: str = "",
        *,
        overwrite: bool = False,
    ) -> Path:
        """
        Safely create a new file (including nested parent directories like
        `chapters/new_sec.tex`) strictly inside `project_root` and refresh the tree.
        Raises `PathTraversalError` (subclass of `SecurityError` and `ValueError`)
        on any traversal, absolute path, or symlink escape attempt.
        """
        if self._project_root is None:
            raise ValueError("Cannot create file: no project root directory is open.")

        target = resolve_safe_path(self._project_root, rel_path, allow_root=False)
        if target.exists():
            if target.is_dir():
                raise IsADirectoryError(f"Path already exists as a directory: {rel_path!r}")
            if not overwrite:
                raise FileExistsError(f"File already exists: {rel_path!r}")

        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-verify parent containment after mkdir in case of race/symlink
        if not target.parent.resolve(strict=False).is_relative_to(self._project_root.resolve(strict=False)):
            raise PathTraversalError(f"Parent directory escaped project root: {rel_path!r}")

        target.write_text(str(content), encoding="utf-8")
        self.refresh()

        rel_posix = target.relative_to(self._project_root).as_posix()
        self._reveal_rel_path(rel_posix)
        self.file_created.emit(str(target))
        self.status_message.emit(f"Created file: {rel_posix}")
        return target

    def create_dir(self, rel_path: Union[str, os.PathLike]) -> Path:
        """
        Safely create a new directory (including nested parents like
        `appendices/app_d`) strictly inside `project_root` and refresh the tree.
        Raises `PathTraversalError` on any traversal, absolute path, or symlink escape.
        """
        if self._project_root is None:
            raise ValueError("Cannot create directory: no project root directory is open.")

        target = resolve_safe_path(self._project_root, rel_path, allow_root=False)
        if target.exists() and not target.is_dir():
            raise FileExistsError(f"A file already exists at directory path: {rel_path!r}")

        target.mkdir(parents=True, exist_ok=True)
        if not target.resolve(strict=False).is_relative_to(self._project_root.resolve(strict=False)):
            raise PathTraversalError(f"Directory escaped project root: {rel_path!r}")

        self.refresh()
        rel_posix = target.relative_to(self._project_root).as_posix()
        self._reveal_rel_path(rel_posix)
        self.folder_created.emit(str(target))
        self.status_message.emit(f"Created folder: {rel_posix}")
        return target

    create_folder = create_dir

    def _reveal_rel_path(self, rel_path: str) -> Optional[QTreeWidgetItem]:
        """Expand ancestor branches and select the tree node for `rel_path`."""
        item = self.find_item_by_rel_path(rel_path)
        if item is None:
            return None
        cursor = item.parent()
        while cursor is not None:
            cursor.setExpanded(True)
            cursor = cursor.parent()
        if bool(item.data(0, ROLE_IS_DIR)):
            item.setExpanded(True)
        self.tree.setCurrentItem(item)
        return item

    # ------------------------------------------------------------------
    # Tree Inspection & File Activation
    # ------------------------------------------------------------------

    def find_item_by_rel_path(self, rel_path: str) -> Optional[QTreeWidgetItem]:
        """Look up a `QTreeWidgetItem` by POSIX relative path (e.g. `chapters/ch1.tex`)."""
        norm = str(rel_path or "").replace("\\", "/").strip("/")
        return self._items_by_rel_path.get(norm)

    def all_relative_paths(self) -> List[str]:
        """Return every indexed relative path in tree traversal order."""
        collected: List[str] = []

        def _walk(item: QTreeWidgetItem) -> None:
            rel = item.data(0, ROLE_REL_PATH)
            if rel:
                collected.append(str(rel))
            for i in range(item.childCount()):
                _walk(item.child(i))

        for idx in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(idx)
            if top is not None:
                _walk(top)
        return collected

    def visible_relative_paths(self) -> List[str]:
        """Return every currently visible (unhidden) relative path in tree order."""
        collected: List[str] = []

        def _walk(item: QTreeWidgetItem) -> None:
            if item.isHidden():
                return
            rel = item.data(0, ROLE_REL_PATH)
            if rel:
                collected.append(str(rel))
            for i in range(item.childCount()):
                _walk(item.child(i))

        for idx in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(idx)
            if top is not None:
                _walk(top)
        return collected

    def activate_item(self, item: Optional[QTreeWidgetItem]) -> Optional[str]:
        """Activate a file item (emitting `file_activated(abs_path)`) or toggle a folder."""
        if item is None:
            return None
        is_dir = bool(item.data(0, ROLE_IS_DIR))
        abs_path = str(item.data(0, ROLE_ABS_PATH) or "")
        if is_dir:
            item.setExpanded(not item.isExpanded())
            return None
        if not abs_path:
            return None
        if self._project_root is not None and not is_within_root(self._project_root, abs_path):
            _logger.warning("Refused activating path outside project root: %s", abs_path)
            return None
        self.file_activated.emit(abs_path)
        return abs_path

    def activate_current_item(self) -> Optional[str]:
        """Activate the currently selected tree item."""
        return self.activate_item(self.tree.currentItem())

    def activate_path(self, rel_or_abs_path: Union[str, os.PathLike]) -> Optional[str]:
        """Programmatically locate and activate a file by relative or absolute path."""
        raw = str(os.fspath(rel_or_abs_path))
        item = self.find_item_by_rel_path(raw)
        if item is None and self._project_root is not None:
            try:
                resolved = Path(raw).resolve(strict=False)
                if resolved.is_relative_to(self._project_root):
                    rel = resolved.relative_to(self._project_root).as_posix()
                    item = self.find_item_by_rel_path(rel)
            except (OSError, ValueError) as exc:
                log_suppressed(_logger, f"Could not map {raw!r} to relative explorer path", exc)
        if item is not None:
            self.tree.setCurrentItem(item)
            return self.activate_item(item)
        return None

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        self._last_dblclick_item_id = id(item)
        self._last_dblclick_ts = time.monotonic()
        self.activate_item(item)

    def _on_item_activated(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        # Avoid double-emission when Qt fires itemActivated immediately after itemDoubleClicked
        if (
            self._last_dblclick_item_id == id(item)
            and (time.monotonic() - self._last_dblclick_ts) < 0.08
        ):
            self._last_dblclick_item_id = None
            return
        self.activate_item(item)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if (
            QT_AVAILABLE
            and watched is self.tree
            and event is not None
            and event.type() == QEvent.Type.KeyPress
        ):
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                curr = self.tree.currentItem()
                if curr is not None and not bool(curr.data(0, ROLE_IS_DIR)):
                    self.activate_item(curr)
                    return True
        if QT_AVAILABLE:
            return bool(super().eventFilter(watched, event))
        return False

    # ------------------------------------------------------------------
    # Interactive Toolbar & Context Menu Handlers
    # ------------------------------------------------------------------

    def open_folder(self, directory: Optional[Union[str, os.PathLike]] = None) -> Optional[Path]:
        """Open `directory` programmatically, or prompt via `QFileDialog.getExistingDirectory` when interactive."""
        chosen = str(os.fspath(directory)) if directory is not None else ""
        if not chosen:
            strings = EXPLORER_I18N.get(self._locale, EXPLORER_I18N["en"])
            start_dir = str(self._project_root) if self._project_root is not None else ""
            chosen = QFileDialog.getExistingDirectory(
                self,
                strings["open_folder_dialog_title"],
                start_dir,
            )
        if not chosen:
            return None
        return self.set_project_root(chosen)

    def _default_creation_prefix(self) -> str:
        curr = self.tree.currentItem()
        if curr is None:
            return ""
        rel = str(curr.data(0, ROLE_REL_PATH) or "")
        if not rel:
            return ""
        if bool(curr.data(0, ROLE_IS_DIR)):
            return f"{rel}/"
        parent_rel = Path(rel).parent.as_posix()
        return "" if parent_rel in ("", ".") else f"{parent_rel}/"

    def _on_new_file_clicked(self, _checked: bool = False) -> None:
        if self._project_root is None:
            return
        strings = EXPLORER_I18N.get(self._locale, EXPLORER_I18N["en"])
        default_text = f"{self._default_creation_prefix()}untitled.tex"
        rel_path, ok = QInputDialog.getText(
            self,
            strings["new_file_prompt_title"],
            strings["new_file_prompt_label"],
            QLineEdit.EchoMode.Normal,
            default_text,
        )
        if not ok or not str(rel_path).strip():
            return
        try:
            created = self.create_file(str(rel_path).strip())
            self.file_activated.emit(str(created))
        except Exception as exc:
            log_suppressed(_logger, f"Interactive create_file failed for {rel_path!r}", exc)
            QMessageBox.warning(self, strings["new_file_prompt_title"], str(exc))

    def _on_new_folder_clicked(self, _checked: bool = False) -> None:
        if self._project_root is None:
            return
        strings = EXPLORER_I18N.get(self._locale, EXPLORER_I18N["en"])
        default_text = f"{self._default_creation_prefix()}new_folder"
        rel_path, ok = QInputDialog.getText(
            self,
            strings["new_folder_prompt_title"],
            strings["new_folder_prompt_label"],
            QLineEdit.EchoMode.Normal,
            default_text,
        )
        if not ok or not str(rel_path).strip():
            return
        try:
            self.create_dir(str(rel_path).strip())
        except Exception as exc:
            log_suppressed(_logger, f"Interactive create_dir failed for {rel_path!r}", exc)
            QMessageBox.warning(self, strings["new_folder_prompt_title"], str(exc))

    def _on_refresh_clicked(self, _checked: bool = False) -> None:
        counts = self.refresh()
        self.status_message.emit(
            f"Refreshed project files ({counts['files']} files, {counts['dirs']} folders)"
        )

    def _on_open_folder_clicked(self, _checked: bool = False) -> None:
        try:
            opened = self.open_folder(None)
            if opened is not None:
                self.status_message.emit(f"Opened folder: {opened.name}")
        except Exception as exc:
            log_suppressed(_logger, "Interactive Open Folder failed", exc)
            strings = EXPLORER_I18N.get(self._locale, EXPLORER_I18N["en"])
            QMessageBox.warning(self, strings["open_folder_dialog_title"], str(exc))

    def _on_context_menu(self, pos: Any) -> None:
        item = self.tree.itemAt(pos)
        strings = EXPLORER_I18N.get(self._locale, EXPLORER_I18N["en"])
        menu = QMenu(self)
        if item is not None and not bool(item.data(0, ROLE_IS_DIR)):
            act_open = menu.addAction(strings["open_action"])
            act_open.triggered.connect(lambda _c=False, it=item: self.activate_item(it))
            menu.addSeparator()
        act_new_file = menu.addAction(strings["new_file"])
        act_new_file.triggered.connect(self._on_new_file_clicked)
        act_new_dir = menu.addAction(strings["new_folder"])
        act_new_dir.triggered.connect(self._on_new_folder_clicked)
        menu.addSeparator()
        act_ref = menu.addAction(strings["refresh"])
        act_ref.triggered.connect(self._on_refresh_clicked)
        if QT_AVAILABLE and hasattr(menu, "exec"):
            menu.exec(self.tree.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------
    # 3-Theme Support (Light / Dark / Book Sepia) & 6-Locale i18n
    # ------------------------------------------------------------------

    def apply_theme(self, theme_name: Any = "light", *, mode: Optional[str] = None) -> str:
        """Apply Light (`'light'`), Dark (`'dark'`), or Book Sepia (`'sepia'`) styling."""
        if isinstance(theme_name, bool):
            canonical = normalize_theme_mode(mode=mode, dark=theme_name)
        else:
            canonical = normalize_theme_mode(mode=str(mode or theme_name or "light"), dark=False)
        self._theme_mode = canonical
        is_dark = canonical == "dark"
        tok = get_theme_tokens(dark=is_dark, mode=canonical)

        qss = (
            f"QWidget#ProjectFileExplorerWidget {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QLabel#ProjectExplorerHeaderLabel {{ color: {tok['text_muted']}; font-size: 10px; "
            f"font-weight: 700; letter-spacing: 0.8px; }}\n"
            f"QLabel#ProjectExplorerCountLabel {{ color: {tok['text_muted']}; font-size: 10px; font-weight: 600; }}\n"
            f"QLabel#ProjectExplorerRootLabel {{ color: {tok['text']}; font-size: 11px; font-weight: 600; "
            f"padding: 2px 4px; background-color: {tok['surface_alt']}; border: 1px solid {tok['divider']}; "
            f"border-radius: 4px; }}\n"
            f"QLineEdit#ProjectExplorerSearchEdit {{ background-color: {tok['input_bg']}; color: {tok['text']}; "
            f"border: 1px solid {tok['border']}; border-radius: 5px; padding: 4px 8px; font-size: 12px; }}\n"
            f"QLineEdit#ProjectExplorerSearchEdit:focus {{ border-color: {tok['accent']}; }}\n"
            f"QPushButton#ProjectExplorerNewFileBtn, QPushButton#ProjectExplorerNewFolderBtn, "
            f"QPushButton#ProjectExplorerRefreshBtn, QPushButton#ProjectExplorerOpenFolderBtn {{ "
            f"background-color: {tok['surface_alt']}; color: {tok['text']}; border: 1px solid {tok['border']}; "
            f"border-radius: 4px; padding: 3px 6px; font-size: 11px; font-weight: 500; }}\n"
            f"QPushButton#ProjectExplorerNewFileBtn:hover, QPushButton#ProjectExplorerNewFolderBtn:hover, "
            f"QPushButton#ProjectExplorerRefreshBtn:hover, QPushButton#ProjectExplorerOpenFolderBtn:hover {{ "
            f"background-color: {tok['hover_bg']}; border-color: {tok['accent']}; }}\n"
            f"QTreeWidget#ProjectExplorerTree {{ background-color: {tok['editor_bg']}; color: {tok['text']}; "
            f"border: 1px solid {tok['divider']}; border-radius: 5px; outline: none; font-size: 12px; }}\n"
            f"QTreeWidget#ProjectExplorerTree::item {{ padding: 3px 4px; border-radius: 4px; }}\n"
            f"QTreeWidget#ProjectExplorerTree::item:hover {{ background-color: {tok['hover_bg']}; }}\n"
            f"QTreeWidget#ProjectExplorerTree::item:selected {{ background-color: {tok['selection_bg']}; "
            f"color: {tok['selection_text']}; }}\n"
        )
        self.setStyleSheet(qss)

        # Update file badge colors to stay crisp under the newly selected theme
        if QT_AVAILABLE:
            for item in self._items_by_rel_path.values():
                if not bool(item.data(0, ROLE_IS_DIR)):
                    route = str(item.data(0, ROLE_ROUTE) or "unknown")
                    item.setForeground(1, QBrush(QColor(_badge_color_for_route(route, tok, is_dark))))
        return canonical

    def retranslate_ui(self, locale: Optional[str] = None) -> Dict[str, Any]:
        """Update visible explorer chrome and layout direction (LTR/RTL) across all 6 locales."""
        resolved = _resolve_explorer_locale(locale)
        self._locale = resolved
        strings = EXPLORER_I18N[resolved]

        self.lbl_header.setText(strings["header"])
        self.search_input.setPlaceholderText(strings["search_placeholder"])
        self.btn_new_file.setText(strings["new_file"])
        self.btn_new_file.setToolTip(strings["new_file_tip"])
        self.btn_new_folder.setText(strings["new_folder"])
        self.btn_new_folder.setToolTip(strings["new_folder_tip"])
        self.btn_refresh.setText(strings["refresh"])
        self.btn_refresh.setToolTip(strings["refresh_tip"])
        self.btn_open_folder.setText(strings["open_folder"])
        self.btn_open_folder.setToolTip(strings["open_folder_tip"])
        self._update_root_label()
        self._update_count_label()

        direction = "ltr"
        try:
            from ..core.i18n import apply_qt_layout_direction

            direction = apply_qt_layout_direction(self, resolved)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying layout direction to ProjectFileExplorerWidget", exc)

        return {"locale": resolved, "direction": direction, "title": strings["title"]}


# ---------------------------------------------------------------------------
# ProjectFileExplorerDock
# ---------------------------------------------------------------------------

class ProjectFileExplorerDock(QDockWidget):
    """Dockable left-panel wrapper around `ProjectFileExplorerWidget` for `MultiWriterApp`."""

    file_activated = pyqtSignal(str)
    project_root_changed = pyqtSignal(str)
    status_message = pyqtSignal(str)

    def __init__(
        self,
        project_root: Optional[Union[str, os.PathLike]] = None,
        parent: Any = None,
    ) -> None:
        super().__init__("Project Files", parent)
        self.setObjectName("ProjectFileExplorerDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.setMinimumWidth(220)
        self._theme_mode: str = "light"
        self._locale: str = "en"

        self.explorer = ProjectFileExplorerWidget(project_root=project_root, parent=self)
        self.setWidget(self.explorer)

        self.explorer.file_activated.connect(self._forward_file_activated)
        self.explorer.project_root_changed.connect(self._forward_root_changed)
        self.explorer.status_message.connect(self._forward_status_message)

        self.apply_theme("light")

    def _forward_file_activated(self, path: str) -> None:
        self.file_activated.emit(str(path))

    def _forward_root_changed(self, root_path: str) -> None:
        self.project_root_changed.emit(str(root_path))

    def _forward_status_message(self, message: str) -> None:
        self.status_message.emit(str(message))

    # Convenience delegations to the wrapped ProjectFileExplorerWidget
    def project_root(self) -> Optional[Path]:
        return self.explorer.project_root()

    def set_project_root(self, root_dir: Union[str, os.PathLike]) -> Path:
        return self.explorer.set_project_root(root_dir)

    def refresh(self) -> Dict[str, int]:
        return self.explorer.refresh()

    def create_file(
        self,
        rel_path: Union[str, os.PathLike],
        content: str = "",
        *,
        overwrite: bool = False,
    ) -> Path:
        return self.explorer.create_file(rel_path, content=content, overwrite=overwrite)

    def create_dir(self, rel_path: Union[str, os.PathLike]) -> Path:
        return self.explorer.create_dir(rel_path)

    def apply_search_filter(self, query: str) -> int:
        return self.explorer.apply_search_filter(query)

    def activate_path(self, rel_or_abs_path: Union[str, os.PathLike]) -> Optional[str]:
        return self.explorer.activate_path(rel_or_abs_path)

    def find_item_by_rel_path(self, rel_path: str) -> Optional[QTreeWidgetItem]:
        return self.explorer.find_item_by_rel_path(rel_path)

    def all_relative_paths(self) -> List[str]:
        return self.explorer.all_relative_paths()

    def visible_relative_paths(self) -> List[str]:
        return self.explorer.visible_relative_paths()

    def apply_theme(self, theme_name: Any = "light", *, mode: Optional[str] = None) -> str:
        """Apply Light, Dark, or Book Sepia styling to both the dock frame and explorer tree."""
        if isinstance(theme_name, bool):
            canonical = normalize_theme_mode(mode=mode, dark=theme_name)
        else:
            canonical = normalize_theme_mode(mode=str(mode or theme_name or "light"), dark=False)
        self._theme_mode = canonical
        tok = get_theme_tokens(dark=(canonical == "dark"), mode=canonical)
        self.setStyleSheet(
            f"QDockWidget#ProjectFileExplorerDock {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QDockWidget#ProjectFileExplorerDock::title {{ background-color: {tok['surface_alt']}; "
            f"color: {tok['text']}; padding: 5px 8px; border-bottom: 1px solid {tok['divider']}; "
            f"font-weight: 600; }}\n"
        )
        self.explorer.apply_theme(canonical)
        return canonical

    def retranslate_ui(self, locale: Optional[str] = None) -> Dict[str, Any]:
        """Retranslate dock title, layout direction, and inner explorer controls across all 6 locales."""
        resolved = _resolve_explorer_locale(locale)
        self._locale = resolved
        strings = EXPLORER_I18N[resolved]
        self.setWindowTitle(strings["title"])
        try:
            from ..core.i18n import apply_qt_layout_direction

            apply_qt_layout_direction(self, resolved)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying layout direction to ProjectFileExplorerDock", exc)
        return self.explorer.retranslate_ui(resolved)


__all__ = [
    "EXPLORER_I18N",
    "EXTENSION_ROUTES",
    "FILE_TYPE_BADGES",
    "NOISE_DIRS",
    "PathTraversalError",
    "ProjectFileExplorerDock",
    "ProjectFileExplorerWidget",
    "ROLE_ABS_PATH",
    "ROLE_BADGE",
    "ROLE_IS_DIR",
    "ROLE_REL_PATH",
    "ROLE_ROUTE",
    "STUDIO_ROUTES",
    "badge_for_extension",
    "is_within_root",
    "resolve_safe_path",
    "route_for_extension",
    "scan_project_tree",
]
