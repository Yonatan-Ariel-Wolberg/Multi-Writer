#!/usr/bin/env python3
r"""
Multi-Writer — HealthBeacon: Cross-Platform 4-Step Graceful Uninstall Wizard
==============================================================================
Module:       uninstaller_gui.py
Layer:        Packaging & Scripts — HealthBeacon Uninstall Wizard
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib; optional PySide6 (LGPLv3) or stdlib tkinter

Purpose:
    Provides a dedicated 4-step cross-OS Graphical & CLI Graceful Uninstall
    Wizard for Multi-Writer across Windows, macOS, and Linux:
      1. Preflight Scan: discovers application files, shortcuts, wrappers/PATH
         entries, caches, offline AI bundles, and Windows HKCU entries while
         explicitly guaranteeing user manuscripts remain untouched.
      2. Dry-Run Preview & Config Policy: previews exact targeted paths,
         reclaimable space, Keep Config vs Purge Config, and `--dry-run --json`.
      3. Graceful Stop & Surgical Removal: stops running Multi-Writer / bundled
         local AI processes cleanly (never self/parent) and removes only planned
         application artifacts.
      4. Zero-Residue Verification Checklist: verifies removal and certifies
         all user manuscript directories remain intact.

Security & Rootless Invariants:
    - Strictly Zero-GPL: LGPLv3 `PySide6` -> stdlib `tkinter` -> interactive CLI.
    - Strictly rootless: never requires elevated privileges or Windows UAC.
    - Never deletes filesystem root, `$HOME`, or user manuscript folders
      (`Documents/Multi-Writer Projects`, `Multi-Writer Projects`,
      `<install_dir>/Projects`).
    - Supports hermetic directory overrides for zero-mutation testing.

Key Exports:
    - `get_default_install_dir`, `scan_uninstall_footprint`,
      `build_uninstall_plan`, `verify_zero_residue`, `execute_graceful_uninstall`
    - `PreflightScanPage`, `DryRunAndConfigPage`, `UninstallExecutionPage`,
      `ZeroResidueChecklistPage`, `MultiWriterUninstallWizard`
    - `tk_gui_uninstaller`, `cli_uninstaller_wizard`, `launch_uninstaller`, `main`
"""

from __future__ import annotations

import argparse
import glob
import json
import logging
import os
import platform
import shutil
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
except ImportError:
    def get_logger(name: str = "uninstaller_gui") -> logging.Logger:
        return logging.getLogger(name)

    def log_suppressed(logger: logging.Logger, context: str, exc: BaseException, *, level: int = logging.DEBUG) -> None:
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)

_logger = get_logger("uninstaller_gui")

try:
    import installer_gui as _installer_mod
except ImportError:
    _installer_mod = None

# Strictly Zero-GPL binding ladder: LGPLv3 PySide6 -> stdlib tkinter -> CLI
QT_BINDING = "headless"
HAS_PYSIDE6 = False
HAS_TKINTER = False

try:
    from PySide6.QtWidgets import (  # type: ignore
        QApplication,
        QCheckBox,
        QHBoxLayout,
        QLabel,
        QMessageBox,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QRadioButton,
        QVBoxLayout,
        QWizard,
        QWizardPage,
    )
    from PySide6.QtCore import Qt, QThread, Signal  # type: ignore
    from PySide6.QtGui import QIcon  # type: ignore

    HAS_PYSIDE6 = True
    QT_BINDING = "PySide6"
except ImportError:
    HAS_PYSIDE6 = False
    try:
        import tkinter as _tk  # noqa: F401
        HAS_TKINTER = True
        QT_BINDING = "tkinter"
    except ImportError:
        HAS_TKINTER = False
        QT_BINDING = "headless"

if not HAS_PYSIDE6:

    def Signal(*_args: Any) -> Any:
        class _HeadlessSignal:
            def connect(self, _fn: Any) -> None:
                pass

            def emit(self, *_a: Any) -> None:
                pass

        return _HeadlessSignal()

    class QThread:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            pass

        def start(self) -> None:
            pass

    class QWizardPage:
        def __init__(self, parent: Any = None, *_a: Any, **_kw: Any) -> None:
            self._wizard = parent
            self.completeChanged = Signal()

        def wizard(self) -> Any:
            return self._wizard

        def setTitle(self, *_a: Any) -> None:
            pass

        def setSubTitle(self, *_a: Any) -> None:
            pass

        def initializePage(self) -> None:
            pass

        def isComplete(self) -> bool:
            return True

    class QWizard:
        DialogCode = type("DialogCode", (), {"Accepted": 1})

        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._pages: List[Any] = []

        def setWindowTitle(self, *_a: Any) -> None:
            pass

        def resize(self, *_a: Any) -> None:
            pass

        def setWindowIcon(self, *_a: Any) -> None:
            pass

        def addPage(self, page: Any) -> None:
            page._wizard = self
            self._pages.append(page)

        def show(self) -> None:
            pass

    setattr(QWizard, "exec", lambda self: 0)

    class QApplication:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            pass

    setattr(QApplication, "exec", lambda self: 0)

    class QLabel:
        def __init__(self, *args: Any, **_kw: Any) -> None:
            self._text = str(args[0]) if args else ""

        def setWordWrap(self, *_a: Any) -> None:
            pass

        def setText(self, t: str) -> None:
            self._text = str(t)

        def text(self) -> str:
            return self._text

        def setStyleSheet(self, *_a: Any) -> None:
            pass

    class QVBoxLayout:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            pass

        def setSpacing(self, *_a: Any) -> None:
            pass

        def addWidget(self, *_a: Any) -> None:
            pass

        def addLayout(self, *_a: Any) -> None:
            pass

        def addStretch(self, *_a: Any) -> None:
            pass

    class QHBoxLayout(QVBoxLayout):
        pass

    class QPlainTextEdit:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._text = ""

        def setReadOnly(self, *_a: Any) -> None:
            pass

        def setPlainText(self, t: str) -> None:
            self._text = str(t)

        def toPlainText(self) -> str:
            return self._text

    class QCheckBox:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._c = False
            self.toggled = Signal()

        def setChecked(self, c: bool) -> None:
            self._c = bool(c)

        def isChecked(self) -> bool:
            return self._c

    class QRadioButton(QCheckBox):
        pass

    class QPushButton:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self.clicked = Signal()

    class QProgressBar:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._val = 0

        def setRange(self, *_a: Any) -> None:
            pass

        def setValue(self, v: int) -> None:
            self._val = int(v)

        def value(self) -> int:
            return self._val

    class QMessageBox:
        @staticmethod
        def warning(*_a: Any) -> None:
            pass

        @staticmethod
        def information(*_a: Any) -> None:
            pass

    class QIcon:
        def __init__(self, *_a: Any) -> None:
            pass


def get_default_install_dir(system_name: Optional[str] = None) -> str:
    """Return the platform-standard per-user Multi-Writer installation folder."""
    sys_name = system_name or platform.system()
    if sys_name == "Windows":
        return os.path.join(os.environ.get("LOCALAPPDATA", "C:\\"), "Programs", "Multi-Writer")
    if sys_name == "Darwin":
        return os.path.expanduser("~/Applications/Multi-Writer")
    return os.path.expanduser("~/.local/share/multi-writer")


def _format_bytes(num_bytes: int) -> str:
    gb = 1024 ** 3
    mb = 1024 ** 2
    kb = 1024
    if num_bytes >= gb:
        return f"{num_bytes / gb:.2f} GB"
    if num_bytes >= mb:
        return f"{num_bytes / mb:.2f} MB"
    if num_bytes >= kb:
        return f"{num_bytes / kb:.1f} KB"
    return f"{int(num_bytes)} B"


def _path_size_bytes(path: str) -> int:
    """Estimate disk usage of a file or directory without following symlinks."""
    if not path or not os.path.lexists(path):
        return 0
    if os.path.islink(path) or os.path.isfile(path):
        try:
            return os.lstat(path).st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        for fname in files:
            fpath = os.path.join(root, fname)
            try:
                total += os.lstat(fpath).st_size
            except OSError:
                continue
    return total


def _resolve_roots(
    home_dir: Optional[str] = None,
    appdata_dir: Optional[str] = None,
    localappdata_dir: Optional[str] = None,
) -> Dict[str, str]:
    eff_home = (
        os.path.abspath(os.path.expanduser(home_dir))
        if home_dir is not None
        else os.path.abspath(os.path.expanduser("~"))
    )
    eff_appdata = (
        os.path.abspath(os.path.expanduser(appdata_dir))
        if appdata_dir is not None
        else (os.path.abspath(os.environ["APPDATA"]) if (home_dir is None and os.environ.get("APPDATA")) else "")
    )
    eff_localappdata = (
        os.path.abspath(os.path.expanduser(localappdata_dir))
        if localappdata_dir is not None
        else (
            os.path.abspath(os.environ["LOCALAPPDATA"])
            if (home_dir is None and os.environ.get("LOCALAPPDATA"))
            else ""
        )
    )
    return {
        "home": eff_home,
        "appdata": eff_appdata,
        "localappdata": eff_localappdata,
    }


def _dedupe_existing(candidates: Sequence[str], protected_roots: Sequence[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    protected_set = {os.path.abspath(p) for p in protected_roots if p}
    for cand in candidates:
        if not cand:
            continue
        absp = os.path.abspath(os.path.expanduser(cand))
        if absp in protected_set or absp in seen:
            continue
        if os.path.lexists(absp):
            seen.add(absp)
            out.append(absp)
    return out


# ---------------------------------------------------------------------------
# Step 1: Preflight Footprint Scanner (Manuscripts Explicitly Guaranteed Safe)
# ---------------------------------------------------------------------------


def scan_uninstall_footprint(
    install_dir: Optional[str] = None,
    *,
    home_dir: Optional[str] = None,
    appdata_dir: Optional[str] = None,
    localappdata_dir: Optional[str] = None,
    system_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Step 1: Read-only preflight scan discovering exact app files, shortcuts,
    PATH launchers, icons, config/cache directories, offline AI bundles,
    Windows HKCU keys, and protected user manuscript directories.
    """
    sys_name = system_name or platform.system()
    roots = _resolve_roots(home_dir=home_dir, appdata_dir=appdata_dir, localappdata_dir=localappdata_dir)
    eff_home = roots["home"]
    eff_appdata = roots["appdata"]
    eff_localappdata = roots["localappdata"]
    protected_roots = [os.path.abspath(os.sep), eff_home]

    target_install = os.path.abspath(os.path.expanduser(install_dir or get_default_install_dir(sys_name)))

    # Protected user manuscripts (NEVER removed by the Graceful Uninstall Wizard!)
    manuscript_candidates = [
        os.path.join(eff_home, "Documents", "Multi-Writer Projects"),
        os.path.join(eff_home, "Multi-Writer Projects"),
        os.path.join(eff_home, ".multi_writer"),
    ]
    if target_install and os.path.isdir(os.path.join(target_install, "Projects")):
        manuscript_candidates.append(os.path.join(target_install, "Projects"))
    if eff_localappdata:
        manuscript_candidates.append(os.path.join(eff_localappdata, "Multi-Writer", "Projects"))
    protected_manuscripts = _dedupe_existing(manuscript_candidates, protected_roots)

    # 1. Application installation files (never deleting an embedded Projects/ folder)
    app_paths: List[str] = []
    if target_install not in protected_roots and os.path.lexists(target_install):
        embedded_projects = os.path.join(target_install, "Projects")
        if os.path.isdir(embedded_projects):
            for entry in sorted(os.listdir(target_install)):
                if entry.lower() == "projects":
                    continue
                app_paths.append(os.path.abspath(os.path.join(target_install, entry)))
        else:
            app_paths.append(target_install)

    # Secondary per-user install locations
    extra_app_candidates = [
        os.path.join(eff_home, "Applications", "Multi-Writer.app"),
        os.path.join(eff_home, "Applications", "Multi-Writer"),
        os.path.join(eff_home, ".local", "share", "multi-writer"),
    ]
    if eff_localappdata:
        extra_app_candidates.extend([
            os.path.join(eff_localappdata, "Programs", "Multi-Writer"),
        ])
    for cand in _dedupe_existing(extra_app_candidates, protected_roots):
        if cand != target_install and not any(cand.startswith(p + os.sep) for p in app_paths) and cand not in app_paths:
            if not os.path.isdir(os.path.join(cand, "Projects")):
                app_paths.append(cand)

    # 2. Shortcuts, icons & PATH launcher wrappers
    shortcut_candidates = [
        os.path.join(eff_home, ".local", "share", "applications", "multi-writer.desktop"),
        os.path.join(eff_home, "Desktop", "multi-writer.desktop"),
        os.path.join(eff_home, "Desktop", "Multi-Writer.desktop"),
        os.path.join(eff_home, "Desktop", "Multi-Writer.command"),
        os.path.join(eff_home, "Desktop", "Multi-Writer.lnk"),
        os.path.join(eff_home, ".local", "bin", "multi-writer"),
        os.path.join(eff_home, ".local", "bin", "uninstall-multi-writer"),
    ]
    icon_glob = os.path.join(eff_home, ".local", "share", "icons", "hicolor", "*", "apps", "multi-writer.png")
    shortcut_candidates.extend(sorted(glob.glob(icon_glob)))
    if eff_appdata:
        start_prog = os.path.join(eff_appdata, "Microsoft", "Windows", "Start Menu", "Programs")
        shortcut_candidates.extend([
            os.path.join(start_prog, "Multi-Writer.lnk"),
            os.path.join(start_prog, "Uninstall Multi-Writer.lnk"),
            os.path.join(start_prog, "Multi-Writer"),
        ])
    shortcuts_and_path = _dedupe_existing(shortcut_candidates, protected_roots)

    # 3. Caches & offline AI / TeX bundles (always safe to remove on uninstall)
    cache_candidates = [
        os.path.join(eff_home, ".cache", "MultiWriterStudio"),
        os.path.join(eff_home, ".cache", "Multi-Writer"),
        os.path.join(eff_home, ".cache", "multi-writer"),
        os.path.join(eff_home, ".local", "share", "MultiWriterStudio"),
        os.path.join(eff_home, ".local", "share", "multi-writer", "ollama_models"),
        os.path.join(eff_home, ".local", "share", "multi-writer", "ollama_bundle"),
        os.path.join(eff_home, ".local", "share", "multi-writer", "tex_bundle"),
        os.path.join(eff_home, ".local", "share", "Multi-Writer", "ollama_models"),
        os.path.join(eff_home, ".local", "share", "Multi-Writer", "ollama_bundle"),
        os.path.join(eff_home, ".local", "share", "Multi-Writer", "tex_bundle"),
        os.path.join(eff_home, ".local", "share", "Multi-Writer"),
        os.path.join(eff_home, "Library", "Caches", "MultiWriterStudio"),
        os.path.join(eff_home, "Library", "Caches", "Multi-Writer"),
        os.path.join(eff_home, "Library", "Application Support", "Multi-Writer", "ollama_models"),
        os.path.join(eff_home, "Library", "Application Support", "Multi-Writer", "ollama_bundle"),
        os.path.join(eff_home, "Library", "Application Support", "Multi-Writer", "tex_bundle"),
        os.path.join(eff_home, "Library", "Saved Application State", "com.multiwriterstudio.Multi-Writer.savedState"),
        os.path.join(eff_home, "Library", "Saved Application State", "com.yonatanwolberg.multiwriter.savedState"),
    ]
    if eff_localappdata:
        cache_candidates.extend([
            os.path.join(eff_localappdata, "MultiWriterStudio"),
            os.path.join(eff_localappdata, "Multi-Writer", "ollama_models"),
            os.path.join(eff_localappdata, "Multi-Writer", "ollama_bundle"),
            os.path.join(eff_localappdata, "Multi-Writer", "tex_bundle"),
            os.path.join(eff_localappdata, "Programs", "Multi-Writer", "ollama_models"),
            os.path.join(eff_localappdata, "Programs", "Multi-Writer", "ollama_bundle"),
            os.path.join(eff_localappdata, "Programs", "Multi-Writer", "tex_bundle"),
        ])
    caches_and_bundles = _dedupe_existing(cache_candidates, protected_roots)

    # 4. User configuration/preferences (kept when Keep Config is selected; purged when Purge Config is selected)
    config_candidates = [
        os.path.join(eff_home, ".config", "MultiWriterStudio"),
        os.path.join(eff_home, ".config", "Multi-Writer"),
        os.path.join(eff_home, ".config", "multi-writer"),
        os.path.join(eff_home, "Library", "Application Support", "MultiWriterStudio"),
        os.path.join(eff_home, "Library", "Application Support", "Multi-Writer"),
        os.path.join(eff_home, "Library", "Preferences", "com.multiwriterstudio.Multi-Writer.plist"),
        os.path.join(eff_home, "Library", "Preferences", "com.yonatanwolberg.multiwriter.plist"),
    ]
    if eff_appdata:
        config_candidates.extend([
            os.path.join(eff_appdata, "MultiWriterStudio"),
            os.path.join(eff_appdata, "Multi-Writer"),
        ])
    config_paths = _dedupe_existing(config_candidates, protected_roots)

    registry_keys = (
        [
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Multi-Writer",
            r"HKCU\Software\MultiWriterStudio\Multi-Writer",
            r"HKCU\Software\MultiWriterStudio",
        ]
        if sys_name == "Windows"
        else []
    )

    reclaimable_bytes = sum(
        _path_size_bytes(p)
        for p in set(app_paths + shortcuts_and_path + caches_and_bundles + config_paths)
    )

    return {
        "system": sys_name,
        "install_dir": target_install,
        "app_paths": app_paths,
        "shortcuts_and_path": shortcuts_and_path,
        "caches_and_bundles": caches_and_bundles,
        "config_paths": config_paths,
        "registry_keys": registry_keys,
        "protected_manuscripts": protected_manuscripts,
        "manuscripts_guaranteed_safe": True,
        "reclaimable_bytes": reclaimable_bytes,
        "reclaimable_human": _format_bytes(reclaimable_bytes),
    }


# ---------------------------------------------------------------------------
# Step 2: Dry-Run Plan Builder (Keep Config vs Purge Config)
# ---------------------------------------------------------------------------


def build_uninstall_plan(
    install_dir: Optional[str] = None,
    *,
    keep_config: bool = False,
    home_dir: Optional[str] = None,
    appdata_dir: Optional[str] = None,
    localappdata_dir: Optional[str] = None,
    system_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Step 2: Build a deterministic, zero-mutation Dry-Run preview plan honoring
    Keep Config vs Purge Config while strictly preserving all manuscripts.
    """
    footprint = scan_uninstall_footprint(
        install_dir=install_dir,
        home_dir=home_dir,
        appdata_dir=appdata_dir,
        localappdata_dir=localappdata_dir,
        system_name=system_name,
    )

    planned: List[str] = []
    seen = set()
    groups = [
        footprint["app_paths"],
        footprint["shortcuts_and_path"],
        footprint["caches_and_bundles"],
    ]
    if not keep_config:
        groups.append(footprint["config_paths"])

    for grp in groups:
        for path in grp:
            if path not in seen:
                seen.add(path)
                planned.append(path)

    kept_config = list(footprint["config_paths"]) if keep_config else []
    reclaim_bytes = sum(_path_size_bytes(p) for p in planned)

    return {
        "dry_run_preview": True,
        "keep_config": bool(keep_config),
        "install_dir": footprint["install_dir"],
        "system": footprint["system"],
        "planned_removals": planned,
        "kept_config_paths": kept_config,
        "registry_keys": list(footprint["registry_keys"]),
        "protected_manuscripts": list(footprint["protected_manuscripts"]),
        "manuscripts_guaranteed_safe": True,
        "reclaimable_bytes": reclaim_bytes,
        "reclaimable_human": _format_bytes(reclaim_bytes),
        "footprint": footprint,
    }


# ---------------------------------------------------------------------------
# Step 3 & Step 4: Graceful Stop + Surgical Removal + Zero-Residue Checklist
# ---------------------------------------------------------------------------


def verify_zero_residue(
    plan: Dict[str, Any],
    *,
    expected_preserved: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """
    Step 4: Inspect every planned removal target and every protected manuscript
    directory to produce an auditable Zero-Residue Verification Checklist.
    """
    remaining: List[str] = []
    checklist: List[Dict[str, Any]] = []

    for path in plan.get("planned_removals") or []:
        exists = os.path.lexists(path)
        if exists:
            remaining.append(path)
        checklist.append(
            {
                "category": "removed_target",
                "path": path,
                "passed": not exists,
                "status": "CLEAN" if not exists else "RESIDUE",
            }
        )

    preserved_list = list(expected_preserved if expected_preserved is not None else plan.get("protected_manuscripts") or [])
    manuscripts_intact = True
    for mpath in preserved_list:
        intact = os.path.lexists(mpath)
        if not intact:
            manuscripts_intact = False
        checklist.append(
            {
                "category": "protected_manuscript",
                "path": mpath,
                "passed": intact,
                "status": "PRESERVED" if intact else "MISSING",
            }
        )

    kept_cfg = list(plan.get("kept_config_paths") or [])
    for cpath in kept_cfg:
        intact = os.path.lexists(cpath)
        checklist.append(
            {
                "category": "kept_config",
                "path": cpath,
                "passed": intact,
                "status": "KEPT" if intact else "ABSENT",
            }
        )

    clean = (len(remaining) == 0) and manuscripts_intact
    return {
        "clean": clean,
        "zero_residue": len(remaining) == 0,
        "manuscripts_intact": manuscripts_intact,
        "remaining_items": remaining,
        "checklist": checklist,
        "summary": (
            "ZERO RESIDUE CERTIFIED — All app artifacts removed and all user manuscripts remain untouched."
            if clean
            else f"Attention: {len(remaining)} residual item(s) remain."
        ),
    }


def execute_graceful_uninstall(
    install_dir: Optional[str] = None,
    *,
    keep_config: bool = False,
    dry_run: bool = False,
    home_dir: Optional[str] = None,
    appdata_dir: Optional[str] = None,
    localappdata_dir: Optional[str] = None,
    stop_processes: Optional[bool] = None,
    clean_registry: Optional[bool] = None,
    system_name: Optional[str] = None,
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> Dict[str, Any]:
    """
    Execute the complete 4-step graceful uninstall pipeline:
    Preflight Scan -> Dry-Run Plan -> Graceful Stop & Surgical Removal -> Zero-Residue Checklist.
    NEVER deletes user manuscript directories.
    """
    def _notify(pct: int, msg: str) -> None:
        if callable(progress_callback):
            progress_callback(pct, msg)

    _notify(10, "Step 1/4: Scanning Multi-Writer installation footprint...")
    plan = build_uninstall_plan(
        install_dir=install_dir,
        keep_config=keep_config,
        home_dir=home_dir,
        appdata_dir=appdata_dir,
        localappdata_dir=localappdata_dir,
        system_name=system_name,
    )

    if dry_run:
        _notify(100, "Dry-run preview complete (zero files modified).")
        return {
            "ok": True,
            "dry_run": True,
            "plan": plan,
            "stopped_pids": [],
            "removed": [],
            "registry_removed": [],
            "errors": [],
            "verification": {
                "clean": True,
                "zero_residue": False,
                "manuscripts_intact": True,
                "remaining_items": list(plan["planned_removals"]),
                "checklist": [],
                "summary": f"Dry-run preview: {len(plan['planned_removals'])} item(s) ready for removal; 0 deleted.",
            },
        }

    is_hermetic = home_dir is not None
    should_stop = (not is_hermetic) if stop_processes is None else bool(stop_processes)
    should_clean_reg = (not is_hermetic) if clean_registry is None else bool(clean_registry)

    _notify(30, "Step 3/4: Gracefully stopping running Multi-Writer processes...")
    stopped_pids: List[int] = []
    if should_stop and _installer_mod is not None and hasattr(_installer_mod, "_stop_running_multi_writer_processes"):
        try:
            stopped_pids = list(_installer_mod._stop_running_multi_writer_processes(system_name=system_name))
        except Exception as exc:
            log_suppressed(_logger, "Graceful process stop sweep raised an exception", exc)

    roots = _resolve_roots(home_dir=home_dir, appdata_dir=appdata_dir, localappdata_dir=localappdata_dir)
    protected_paths = {
        os.path.abspath(os.sep),
        roots["home"],
        *{os.path.abspath(p) for p in plan["protected_manuscripts"]},
    }

    removed: List[str] = []
    errors: List[str] = []
    targets = list(plan["planned_removals"])
    total = max(1, len(targets))

    for idx, target in enumerate(targets, start=1):
        pct = 35 + int((idx / total) * 45)
        _notify(pct, f"Removing {os.path.basename(target) or target}...")
        abs_target = os.path.abspath(target)
        if abs_target in protected_paths:
            errors.append(f"Refused to remove protected path: {abs_target}")
            continue
        if not os.path.lexists(abs_target):
            continue
        try:
            if os.path.isdir(abs_target) and not os.path.islink(abs_target):
                shutil.rmtree(abs_target)
            else:
                os.unlink(abs_target)
            removed.append(abs_target)
        except OSError as exc:
            errors.append(f"{abs_target}: {exc}")

    registry_removed: List[str] = []
    if should_clean_reg and _installer_mod is not None and hasattr(_installer_mod, "_clean_windows_hkcu_registry_keys"):
        try:
            registry_removed = list(_installer_mod._clean_windows_hkcu_registry_keys(system_name=system_name))
        except Exception as exc:
            log_suppressed(_logger, "HKCU registry cleanup failed", exc)

    _notify(90, "Step 4/4: Running Zero-Residue Verification Checklist...")
    verification = verify_zero_residue(plan)
    _notify(100, verification["summary"])

    return {
        "ok": (len(errors) == 0) and bool(verification["clean"]),
        "dry_run": False,
        "plan": plan,
        "stopped_pids": stopped_pids,
        "removed": removed,
        "registry_removed": registry_removed,
        "errors": errors,
        "verification": verification,
    }


# ---------------------------------------------------------------------------
# 4-Step Zero-GPL Graphical Uninstall Wizard (PySide6)
# ---------------------------------------------------------------------------


class _UninstallWorker(QThread):
    progress = Signal(int, str)
    finished = Signal(dict)

    def __init__(self, install_dir: str, keep_config: bool) -> None:
        super().__init__()
        self.install_dir = install_dir
        self.keep_config = keep_config

    def run(self) -> None:
        res = execute_graceful_uninstall(
            install_dir=self.install_dir,
            keep_config=self.keep_config,
            dry_run=False,
            progress_callback=lambda pct, msg: self.progress.emit(pct, msg),
        )
        self.finished.emit(res)


class PreflightScanPage(QWizardPage):
    """Step 1: Shows exact discovered files/shortcuts/PATH & guarantees manuscripts are untouched."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setTitle("Step 1 of 4 — Preflight Footprint Scan")
        self.setSubTitle(
            "Inspect exact Multi-Writer binaries, shortcuts, and launchers. "
            "Your manuscripts in Documents/Multi-Writer Projects are NEVER touched."
        )
        layout = QVBoxLayout(self)
        self.guarantee_lbl = QLabel(
            "<b>Manuscript Safety Guarantee:</b> This uninstall wizard NEVER deletes user manuscripts."
        )
        self.guarantee_lbl.setWordWrap(True)
        layout.addWidget(self.guarantee_lbl)

        self.scan_view = QPlainTextEdit()
        self.scan_view.setReadOnly(True)
        layout.addWidget(self.scan_view)

    def initializePage(self) -> None:
        wiz = self.wizard()
        fp = scan_uninstall_footprint(install_dir=getattr(wiz, "target_dir", None))
        wiz.footprint = fp
        lines = [
            f"Install Directory: {fp['install_dir']}",
            f"Estimated Reclaimable Space: {fp['reclaimable_human']}",
            "",
            f"Application Paths ({len(fp['app_paths'])}):",
            *(f"  - {p}" for p in fp["app_paths"] or ["(none found)"]),
            "",
            f"Shortcuts & PATH Wrappers ({len(fp['shortcuts_and_path'])}):",
            *(f"  - {p}" for p in fp["shortcuts_and_path"] or ["(none found)"]),
            "",
            f"Caches & Offline AI Bundles ({len(fp['caches_and_bundles'])}):",
            *(f"  - {p}" for p in fp["caches_and_bundles"] or ["(none found)"]),
            "",
            f"Protected User Manuscripts (NEVER TOUCHED — {len(fp['protected_manuscripts'])}):",
            *(f"  [SAFE] {p}" for p in fp["protected_manuscripts"] or ["Documents/Multi-Writer Projects (preserved)"]),
        ]
        self.scan_view.setPlainText("\n".join(lines))


class DryRunAndConfigPage(QWizardPage):
    """Step 2: Dry-Run Preview & Keep Config vs Purge Config selection."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setTitle("Step 2 of 4 — Dry-Run Preview & Configuration Policy")
        self.setSubTitle("Review every item to be removed and choose whether to keep or purge app settings.")

        layout = QVBoxLayout(self)
        self.rb_purge_cfg = QRadioButton("Purge app configuration & caches (recommended for a clean slate)")
        self.rb_keep_cfg = QRadioButton("Keep my preferences (~/.config/MultiWriterStudio) for future reinstall")
        self.rb_purge_cfg.setChecked(True)
        self.rb_keep_cfg.toggled.connect(self._refresh_preview)
        layout.addWidget(self.rb_purge_cfg)
        layout.addWidget(self.rb_keep_cfg)

        self.preview_box = QPlainTextEdit()
        self.preview_box.setReadOnly(True)
        layout.addWidget(self.preview_box)

    def keep_config_selected(self) -> bool:
        return bool(self.rb_keep_cfg.isChecked())

    def _refresh_preview(self, *_args: Any) -> None:
        wiz = self.wizard()
        if wiz is None:
            return
        plan = build_uninstall_plan(
            install_dir=getattr(wiz, "target_dir", None),
            keep_config=self.keep_config_selected(),
        )
        wiz.plan = plan
        lines = [
            f"Dry-Run Preview: {len(plan['planned_removals'])} item(s) scheduled ({plan['reclaimable_human']})",
            "Manuscripts untouched: YES (guaranteed)",
            "",
            *[f"  [REMOVE] {p}" for p in plan["planned_removals"]],
            *[f"  [KEEP CONFIG] {p}" for p in plan["kept_config_paths"]],
            *[f"  [PROTECTED] {p}" for p in plan["protected_manuscripts"]],
        ]
        self.preview_box.setPlainText("\n".join(lines))

    def initializePage(self) -> None:
        wiz = self.wizard()
        if getattr(wiz, "initial_keep_config", False):
            self.rb_keep_cfg.setChecked(True)
            self.rb_purge_cfg.setChecked(False)
        self._refresh_preview()


class UninstallExecutionPage(QWizardPage):
    """Step 3: Graceful process stop and surgical removal with live progress."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setTitle("Step 3 of 4 — Graceful Stop & Surgical Removal")
        self.setSubTitle("Stopping Multi-Writer processes and removing application files safely.")
        layout = QVBoxLayout(self)
        self.status_lbl = QLabel("Ready to begin removal...")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        layout.addWidget(self.status_lbl)
        layout.addWidget(self.progress_bar)
        layout.addStretch()
        self._done = False
        self._worker: Optional[_UninstallWorker] = None

    def initializePage(self) -> None:
        self._done = False
        self.progress_bar.setValue(0)
        wiz = self.wizard()
        keep_cfg = wiz.dryrun_page.keep_config_selected() if hasattr(wiz, "dryrun_page") else False
        if HAS_PYSIDE6:
            self._worker = _UninstallWorker(wiz.target_dir, keep_cfg)
            self._worker.progress.connect(self._on_progress)
            self._worker.finished.connect(self._on_finished)
            self._worker.start()
        else:
            res = execute_graceful_uninstall(
                install_dir=wiz.target_dir,
                keep_config=keep_cfg,
                progress_callback=self._on_progress,
            )
            self._on_finished(res)

    def _on_progress(self, pct: int, msg: str) -> None:
        self.progress_bar.setValue(pct)
        self.status_lbl.setText(msg)

    def _on_finished(self, result: Dict[str, Any]) -> None:
        wiz = self.wizard()
        if wiz is not None:
            wiz.last_result = result
        self._done = True
        self.progress_bar.setValue(100)
        self.status_lbl.setText(result.get("verification", {}).get("summary", "Uninstall finished."))
        self.completeChanged.emit()

    def isComplete(self) -> bool:
        return self._done


class ZeroResidueChecklistPage(QWizardPage):
    """Step 4: Zero-residue post-uninstall verification checklist."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setTitle("Step 4 of 4 — Zero-Residue Verification Checklist")
        self.setSubTitle("Post-removal verification confirming zero app residue and intact user manuscripts.")
        layout = QVBoxLayout(self)
        self.summary_lbl = QLabel("")
        self.summary_lbl.setWordWrap(True)
        layout.addWidget(self.summary_lbl)
        self.checklist_view = QPlainTextEdit()
        self.checklist_view.setReadOnly(True)
        layout.addWidget(self.checklist_view)

    def initializePage(self) -> None:
        wiz = self.wizard()
        res = getattr(wiz, "last_result", None) or {}
        ver = res.get("verification") or {}
        self.summary_lbl.setText(f"<b>{ver.get('summary', 'Verification complete.')}</b>")
        lines = []
        for item in ver.get("checklist") or []:
            mark = "✓" if item.get("passed") else "!"
            lines.append(f"[{mark} {item.get('status')}] {item.get('path')}")
        if not lines:
            lines.append("[✓ CLEAN] No Multi-Writer application artifacts remain on this system.")
        self.checklist_view.setPlainText("\n".join(lines))


class MultiWriterUninstallWizard(QWizard):
    """Dedicated 4-step cross-OS Zero-GPL Graphical Graceful Uninstall Wizard."""

    def __init__(
        self,
        target_dir: Optional[str] = None,
        *,
        keep_config: bool = False,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.target_dir: str = os.path.abspath(os.path.expanduser(target_dir or get_default_install_dir()))
        self.initial_keep_config: bool = bool(keep_config)
        self.footprint: Dict[str, Any] = {}
        self.plan: Dict[str, Any] = {}
        self.last_result: Optional[Dict[str, Any]] = None

        self.setWindowTitle("Multi-Writer Graceful Uninstall Wizard (4-Step)")
        self.resize(620, 460)
        icon_path = os.path.join(os.path.dirname(__file__), "icon.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.preflight_page = PreflightScanPage(self)
        self.dryrun_page = DryRunAndConfigPage(self)
        self.execution_page = UninstallExecutionPage(self)
        self.verification_page = ZeroResidueChecklistPage(self)

        self.addPage(self.preflight_page)
        self.addPage(self.dryrun_page)
        self.addPage(self.execution_page)
        self.addPage(self.verification_page)


# ---------------------------------------------------------------------------
# Stdlib Tkinter Fallback & CLI Entry Points
# ---------------------------------------------------------------------------


def tk_gui_uninstaller(target_dir: Optional[str] = None, *, keep_config: bool = False) -> int:
    """Zero-GPL stdlib Tkinter fallback for the 4-step Graceful Uninstall Wizard."""
    import tkinter as tk
    from tkinter import messagebox

    install_dir = os.path.abspath(os.path.expanduser(target_dir or get_default_install_dir()))
    root = tk.Tk()
    root.title("Multi-Writer Graceful Uninstall Wizard")
    root.geometry("560x360")
    root.resizable(False, False)

    keep_var = tk.BooleanVar(value=bool(keep_config))
    status_var = tk.StringVar(value="Step 1/4: Ready — manuscripts in Documents/Multi-Writer Projects are NEVER touched.")
    rc = [0]

    tk.Label(root, text="Multi-Writer 4-Step Graceful Uninstall Wizard", font=("TkDefaultFont", 12, "bold")).pack(
        anchor="w", padx=16, pady=(14, 4)
    )
    tk.Label(root, text=f"Target: {install_dir}").pack(anchor="w", padx=16)
    tk.Checkbutton(root, text="Keep configuration preferences (~/.config/MultiWriterStudio)", variable=keep_var).pack(
        anchor="w", padx=16, pady=(6, 4)
    )

    preview = tk.Text(root, height=10, width=66)
    preview.pack(padx=16, pady=6)

    def _refresh_preview() -> None:
        plan = build_uninstall_plan(install_dir, keep_config=keep_var.get())
        preview.delete("1.0", "end")
        preview.insert(
            "end",
            f"Dry-Run Preview: {len(plan['planned_removals'])} item(s) ({plan['reclaimable_human']})\n"
            "Manuscripts guaranteed untouched: YES\n\n"
            + "\n".join(f"  - {p}" for p in plan["planned_removals"]),
        )

    _refresh_preview()
    tk.Label(root, textvariable=status_var).pack(anchor="w", padx=16)

    def _run() -> None:
        res = execute_graceful_uninstall(install_dir=install_dir, keep_config=keep_var.get(), dry_run=False)
        status_var.set(res["verification"]["summary"])
        messagebox.showinfo("Uninstall Complete", res["verification"]["summary"])
        rc[0] = 0 if res["ok"] else 1
        root.destroy()

    row = tk.Frame(root)
    row.pack(fill="x", padx=16, pady=10)
    tk.Button(row, text="Cancel", command=root.destroy).pack(side="right", padx=(6, 0))
    tk.Button(row, text="Uninstall Safely", command=_run).pack(side="right")
    tk.Button(row, text="Refresh Dry-Run", command=_refresh_preview).pack(side="left")

    root.mainloop()
    return rc[0]


def cli_uninstaller_wizard(
    target_dir: Optional[str] = None,
    *,
    dry_run: bool = False,
    keep_config: bool = False,
    assume_yes: bool = False,
    as_json: bool = False,
    home_dir: Optional[str] = None,
    appdata_dir: Optional[str] = None,
    localappdata_dir: Optional[str] = None,
) -> int:
    """Interactive or automated 4-step CLI Graceful Uninstall Wizard."""
    plan = build_uninstall_plan(
        install_dir=target_dir,
        keep_config=keep_config,
        home_dir=home_dir,
        appdata_dir=appdata_dir,
        localappdata_dir=localappdata_dir,
    )

    if dry_run:
        res = execute_graceful_uninstall(
            install_dir=target_dir,
            keep_config=keep_config,
            dry_run=True,
            home_dir=home_dir,
            appdata_dir=appdata_dir,
            localappdata_dir=localappdata_dir,
        )
        if as_json:
            print(json.dumps(res, indent=2))
        else:
            print("=" * 60)
            print("Multi-Writer 4-Step Graceful Uninstall Wizard [DRY-RUN]")
            print("=" * 60)
            print(f"Install dir: {plan['install_dir']}")
            print(f"Keep config: {'YES' if keep_config else 'NO'}")
            print(f"Manuscripts protected: {len(plan['protected_manuscripts'])} (NEVER touched)")
            print(f"\nPlanned removals ({len(plan['planned_removals'])}, {plan['reclaimable_human']}):")
            for item in plan["planned_removals"]:
                print(f"  [would-remove] {item}")
            for item in plan["protected_manuscripts"]:
                print(f"  [protected]    {item}")
        return 0

    if not assume_yes:
        print("=" * 60)
        print("Multi-Writer 4-Step Graceful Uninstall Wizard")
        print("=" * 60)
        print(f"Step 1/4 Preflight: {len(plan['planned_removals'])} item(s) ({plan['reclaimable_human']})")
        print("Manuscripts in Documents/Multi-Writer Projects are NEVER touched.")
        try:
            ans = input("Proceed with graceful uninstall? [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            ans = "n"
        if ans not in ("y", "yes"):
            print("Uninstall cancelled (zero files modified).")
            return 0

    res = execute_graceful_uninstall(
        install_dir=target_dir,
        keep_config=keep_config,
        dry_run=False,
        home_dir=home_dir,
        appdata_dir=appdata_dir,
        localappdata_dir=localappdata_dir,
        progress_callback=(None if as_json else lambda pct, msg: print(f"[{pct:3d}%] {msg}")),
    )
    if as_json:
        print(json.dumps(res, indent=2))
    else:
        print(f"\nZero-Residue Check: {res['verification']['summary']}")
    return 0 if res["ok"] else 1


def launch_uninstaller(
    target_dir: Optional[str] = None,
    *,
    keep_config: bool = False,
) -> int:
    """Launch the best available Zero-GPL UI (PySide6 -> tkinter -> CLI)."""
    if HAS_PYSIDE6:
        app = QApplication.instance() if hasattr(QApplication, "instance") else None
        if app is None:
            app = QApplication(sys.argv)
        wiz = MultiWriterUninstallWizard(target_dir=target_dir, keep_config=keep_config)
        wiz.show()
        run_dialog = getattr(wiz, "exec")
        run_dialog()
        return 0

    has_display = (
        sys.platform in ("win32", "darwin")
        or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    )
    if HAS_TKINTER and has_display:
        try:
            return tk_gui_uninstaller(target_dir=target_dir, keep_config=keep_config)
        except Exception as exc:
            log_suppressed(_logger, "Tkinter uninstaller fallback failed; using CLI", exc)
    return cli_uninstaller_wizard(target_dir=target_dir, keep_config=keep_config)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Multi-Writer 4-Step Graceful Uninstall Wizard (Zero-GPL, Manuscript-Safe)"
    )
    parser.add_argument("--target-dir", default=None, help="Override Multi-Writer installation directory")
    parser.add_argument("--dry-run", action="store_true", help="Preview exact removals without deleting anything")
    parser.add_argument("--keep-config", action="store_true", help="Preserve user configuration preferences")
    parser.add_argument("--purge-config", action="store_true", help="Remove app configuration preferences (default)")
    parser.add_argument("--cli", action="store_true", help="Run interactive command-line uninstall wizard")
    parser.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt in CLI mode")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output in CLI / dry-run mode")
    args = parser.parse_args(argv)

    keep_cfg = bool(args.keep_config) and not bool(args.purge_config)
    if args.dry_run or args.cli or args.yes or args.json:
        return cli_uninstaller_wizard(
            target_dir=args.target_dir,
            dry_run=args.dry_run,
            keep_config=keep_cfg,
            assume_yes=args.yes,
            as_json=args.json,
        )
    return launch_uninstaller(target_dir=args.target_dir, keep_config=keep_cfg)


if __name__ == "__main__":
    sys.exit(main())
