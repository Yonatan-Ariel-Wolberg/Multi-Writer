#!/usr/bin/env python3
r"""
Multi-Writer — Cross-Platform Graphical & CLI Setup Wizard
======================================================================
Module:       installer_gui.py
Layer:        Packaging & Scripts
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib; optional PySide6 (LGPLv3 preferred), PyQt6, or tkinter

Purpose:
    Provides an interactive rootless setup wizard and clean uninstaller for
    Multi-Writer across Windows, macOS, and Linux, handling destination
    validation, disk-space checks, dual-package copying (`multi_writer` +
    `multiwriter`), optional isolated `.venv` provisioning, and OS shortcuts.

Key Invariants & Design Notes:
    - Strictly rootless: installs into per-user directories (`%LOCALAPPDATA%\Programs`,
      `~/Applications`, `~/.local/share/multi-writer`) without admin elevation.
    - PySide6-first fallback ladder: prefers LGPLv3 `PySide6`, falls back to
      legacy `PyQt6`, then stdlib `tkinter`, then an interactive CLI wizard.
    - Windows `.lnk` shortcuts invoke a static PowerShell script via UTF-16LE
      `-EncodedCommand` reading strictly from env vars (zero string interpolation).
    - Clean uninstallation deletes app binaries, shortcuts, and Ollama/Qt caches
      while preserving user manuscripts unless `--purge-user-data` is explicit.
"""

import base64
import glob
import logging
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
from typing import Any, Dict, List, Optional

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
except ImportError:
    def get_logger(name: str = "installer_gui") -> logging.Logger:
        return logging.getLogger(name)

    def log_suppressed(logger: logging.Logger, context: str, exc: BaseException, *, level: int = logging.DEBUG) -> None:
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)

_logger = get_logger("installer_gui")

try:
    from multi_writer.core.project import get_default_user_projects_dir
except ImportError:
    def get_default_user_projects_dir() -> str:
        home = os.path.expanduser("~")
        return home if os.path.isdir(home) else os.getcwd()

# Binding fallback ladder: LGPLv3 PySide6 -> legacy PyQt6 -> stdlib tkinter -> headless CLI
QT_BINDING = "headless"
HAS_PYQT = False
HAS_TKINTER = False

try:
    from PySide6.QtWidgets import (  # type: ignore
        QApplication,
        QCheckBox,
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QVBoxLayout,
        QWizard,
        QWizardPage,
    )
    from PySide6.QtCore import Qt, QThread, Signal as pyqtSignal  # type: ignore
    from PySide6.QtGui import QFont, QIcon, QPixmap  # type: ignore

    HAS_PYQT = True
    QT_BINDING = "PySide6"
except ImportError:
    try:
        from PyQt6.QtWidgets import (
            QApplication,
            QCheckBox,
            QFileDialog,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QMessageBox,
            QProgressBar,
            QPushButton,
            QVBoxLayout,
            QWizard,
            QWizardPage,
        )
        from PyQt6.QtCore import Qt, QThread, pyqtSignal
        from PyQt6.QtGui import QFont, QIcon, QPixmap

        HAS_PYQT = True
        QT_BINDING = "PyQt6"
    except ImportError:
        HAS_PYQT = False
        try:
            import tkinter as _tk  # noqa: F401
            HAS_TKINTER = True
            QT_BINDING = "tkinter"
        except ImportError:
            HAS_TKINTER = False
            QT_BINDING = "headless"

if not HAS_PYQT:

    def pyqtSignal(*args):
        class Signal:
            def connect(self, f):
                pass

            def emit(self, *a):
                pass

        return Signal()

    class QThread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

    class QWizardPage:
        def __init__(self, parent=None, *args, **kwargs):
            self._wizard = parent
            self.completeChanged = pyqtSignal()

        def wizard(self):
            return self._wizard

        def setTitle(self, *a):
            pass

        def setSubTitle(self, *a):
            pass

        def registerField(self, *a):
            pass

        def initializePage(self):
            pass

        def validatePage(self):
            return True

        def isComplete(self):
            return True

    class QWizard:
        DialogCode = type("DialogCode", (), {"Accepted": 1})

        def __init__(self, *args, **kwargs):
            pass

        def setWindowTitle(self, *a):
            pass

        def resize(self, *a):
            pass

        def setWindowIcon(self, *a):
            pass

        def addPage(self, page):
            page._wizard = self

        def show(self):
            pass

        def exec(self):
            return 0

    class QApplication:
        def __init__(self, *args, **kwargs):
            pass

        def exec(self):
            return 0

    class QLabel:
        def __init__(self, *args, **kwargs):
            self._text = args[0] if args else ""

        def setPixmap(self, *a):
            pass

        def setAlignment(self, *a):
            pass

        def setWordWrap(self, *a):
            pass

        def setText(self, t):
            self._text = t

        def text(self):
            return self._text

        def setStyleSheet(self, *a):
            pass

    class QVBoxLayout:
        def __init__(self, *args, **kwargs):
            pass

        def setSpacing(self, *a):
            pass

        def addWidget(self, *a):
            pass

        def addLayout(self, *a):
            pass

        def addStretch(self, *a):
            pass

    class QHBoxLayout(QVBoxLayout):
        pass

    class QLineEdit:
        def __init__(self, text=""):
            self._t = text
            self.textChanged = pyqtSignal(str)

        def text(self):
            return self._t

        def setText(self, t):
            self._t = t

    class QPushButton:
        def __init__(self, *args):
            self.clicked = pyqtSignal()

    class QCheckBox:
        def __init__(self, *args):
            self._c = True

        def setChecked(self, c):
            self._c = c

        def isChecked(self):
            return self._c

    class QProgressBar:
        def __init__(self, *args):
            self._value = 0

        def setRange(self, *a):
            pass

        def setValue(self, val):
            self._value = val

        def value(self):
            return self._value

    class QMessageBox:
        StandardButton = type("StandardButton", (), {"Yes": 1, "No": 2})

        @staticmethod
        def critical(*a):
            pass

        @staticmethod
        def warning(*a):
            pass

        @staticmethod
        def information(*a):
            pass

        @staticmethod
        def question(*a):
            return 2

    class QFileDialog:
        @staticmethod
        def getExistingDirectory(*a):
            return ""

    class Qt:
        class AspectRatioMode:
            KeepAspectRatio = 1

        class TransformationMode:
            SmoothTransformation = 1

        class AlignmentFlag:
            AlignCenter = 1

    class QPixmap:
        def __init__(self, *a):
            pass

        def scaled(self, *a):
            return self

    class QIcon:
        def __init__(self, *a):
            pass

    class QFont:
        def __init__(self, *a):
            pass


# Static PowerShell script reading strictly from environment variables (zero string interpolation -> immune to injection)
_PS_CREATE_SHORTCUT_SCRIPT = (
    "$ErrorActionPreference = 'Stop'\n"
    "$ws = New-Object -ComObject WScript.Shell\n"
    "$sc = $ws.CreateShortcut($env:MW_LNK_PATH)\n"
    "$sc.TargetPath = $env:MW_TARGET_PATH\n"
    "$sc.Arguments = $env:MW_ARGUMENTS\n"
    "$sc.WorkingDirectory = $env:MW_WORKDIR\n"
    "if ($env:MW_ICON_PATH -and (Test-Path -LiteralPath $env:MW_ICON_PATH)) {\n"
    "    $sc.IconLocation = ($env:MW_ICON_PATH + ',0')\n"
    "}\n"
    "$sc.Save()\n"
)

INSTALL_PACKAGES = ("multi_writer", "multiwriter")
INSTALL_FILES = (
    "run.py",
    "pyproject.toml",
    "setup.py",
    "requirements.txt",
    "requirements.lock",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "SECURITY.md",
    "licenses",
    "icon.png",
    "icon.ico",
    "icon.icns",
    "README.md",
    "uninstall.sh",
    "uninstall.ps1",
)


def get_default_install_dir() -> str:
    """Return a platform-appropriate default install directory that avoids ~/Multi-Writer git clone collisions."""
    sys_name = platform.system()
    if sys_name == "Windows":
        return os.path.join(os.environ.get("LOCALAPPDATA", "C:\\"), "Programs", "Multi-Writer")
    if sys_name == "Darwin":
        return os.path.expanduser("~/Applications/Multi-Writer")
    return os.path.expanduser("~/.local/share/multi-writer")


def _format_bytes(num_bytes: int) -> str:
    """Format byte counts into human-readable MB/GB strings."""
    gb = 1024 ** 3
    mb = 1024 ** 2
    if num_bytes >= gb:
        return f"{num_bytes / gb:.2f} GB"
    return f"{max(0.1, num_bytes / mb):.1f} MB"


def get_free_disk_space_bytes(path: str) -> int:
    """Compute real available free disk space for `path` via shutil.disk_usage."""
    probe = os.path.abspath(os.path.expanduser(path)) if path else os.path.abspath(os.sep)
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    if not probe or not os.path.exists(probe):
        probe = os.path.abspath(os.sep)
    return shutil.disk_usage(probe).free


def estimate_required_space_bytes(src_dir: str) -> int:
    """Estimate bytes needed to copy Multi-Writer packages and files from `src_dir`."""
    total = 0
    for pkg in INSTALL_PACKAGES:
        pkg_path = os.path.join(src_dir, pkg)
        if os.path.isdir(pkg_path):
            for root, dirs, files in os.walk(pkg_path):
                dirs[:] = [d for d in dirs if d != "__pycache__"]
                for fname in files:
                    if fname.endswith((".pyc", ".pyo")):
                        continue
                    fpath = os.path.join(root, fname)
                    if os.path.isfile(fpath) and not os.path.islink(fpath):
                        total += os.path.getsize(fpath)

    for fname in INSTALL_FILES:
        fpath = os.path.join(src_dir, fname)
        if os.path.isfile(fpath):
            total += os.path.getsize(fpath)
        elif os.path.isdir(fpath):
            for root, _dirs, files in os.walk(fpath):
                for subname in files:
                    subpath = os.path.join(root, subname)
                    if os.path.isfile(subpath) and not os.path.islink(subpath):
                        total += os.path.getsize(subpath)

    dist_bin = os.path.join(src_dir, "dist", "Multi-Writer")
    if os.path.isdir(dist_bin):
        for root, _, files in os.walk(dist_bin):
            for fname in files:
                fpath = os.path.join(root, fname)
                if os.path.isfile(fpath) and not os.path.islink(fpath):
                    total += os.path.getsize(fpath)

    # Minimum safety floor (2 MB) for launcher metadata & shortcuts
    return max(total, 2 * 1024 * 1024)


def _validate_non_overlapping_paths(src_dir: str, target_dir: str) -> None:
    """Prevent self-wiping when target_dir equals or overlaps src_dir (resolved through symlinks)."""
    if not target_dir or not target_dir.strip():
        raise ValueError("Installation destination directory cannot be empty.")

    real_src = os.path.realpath(os.path.abspath(os.path.expanduser(src_dir)))
    real_dst = os.path.realpath(os.path.abspath(os.path.expanduser(target_dir)))

    if real_src == real_dst:
        raise ValueError(
            f"Refusing to install into the source directory ({real_src}). "
            "Choose a separate destination directory."
        )

    try:
        common = os.path.commonpath([real_src, real_dst])
    except ValueError:
        # Different drives on Windows cannot overlap
        return

    if common == real_src or common == real_dst:
        raise ValueError(
            f"Installation destination ({real_dst}) overlaps source directory ({real_src}). "
            "Choose a non-overlapping destination directory."
        )


def _encode_powershell_command(script: str) -> str:
    """Encode a PowerShell script as UTF-16LE base64 for `-EncodedCommand`."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def resolve_launch_command(target_dir: str, system_name: Optional[str] = None) -> List[str]:
    """
    Resolve the preferred executable command to launch Multi-Writer from `target_dir`:
    1. Bundled standalone executable in `target_dir/bin/Multi-Writer(.exe)` (or macOS `.app`)
    2. Isolated virtual environment interpreter in `target_dir/.venv` running `target_dir/run.py`
    3. Current Python interpreter (`sys.executable`) running `target_dir/run.py`
    Never blindly falls back to an unconfigured system python3/pythonw.exe when a bundled
    binary or isolated .venv exists.
    """
    sys_name = system_name or platform.system()
    target_abs = os.path.abspath(os.path.expanduser(target_dir))
    run_py = os.path.join(target_abs, "run.py")

    if sys_name == "Windows":
        bundled_exe = os.path.join(target_abs, "bin", "Multi-Writer.exe")
        if os.path.isfile(bundled_exe):
            return [bundled_exe]

        venv_pythonw = os.path.join(target_abs, ".venv", "Scripts", "pythonw.exe")
        if os.path.isfile(venv_pythonw):
            return [venv_pythonw, run_py]

        venv_python = os.path.join(target_abs, ".venv", "Scripts", "python.exe")
        if os.path.isfile(venv_python):
            return [venv_python, run_py]
    else:
        bundled_bin = os.path.join(target_abs, "bin", "Multi-Writer")
        if os.path.isfile(bundled_bin):
            return [bundled_bin]

        if sys_name == "Darwin":
            bundled_app_bin = os.path.join(
                target_abs, "bin", "Multi-Writer.app", "Contents", "MacOS", "Multi-Writer"
            )
            if os.path.isfile(bundled_app_bin):
                return [bundled_app_bin]

        venv_python = os.path.join(target_abs, ".venv", "bin", "python")
        if os.path.isfile(venv_python):
            return [venv_python, run_py]

        venv_python3 = os.path.join(target_abs, ".venv", "bin", "python3")
        if os.path.isfile(venv_python3):
            return [venv_python3, run_py]

    return [sys.executable, run_py]


def _create_windows_lnk(lnk_path: str, target_dir: str) -> None:
    """Create a Windows .lnk shortcut using PowerShell -EncodedCommand with env-var parameter passing."""
    cmd = resolve_launch_command(target_dir, system_name="Windows")
    target_path = cmd[0]
    arguments = " ".join(f'"{arg}"' for arg in cmd[1:])
    icon_ico = os.path.join(target_dir, "icon.ico")
    workdir = get_default_user_projects_dir()
    # Pass all paths via process env vars so apostrophes, spaces, or `$` never inject into PowerShell
    encoded_cmd = _encode_powershell_command(_PS_CREATE_SHORTCUT_SCRIPT)

    env = os.environ.copy()
    env.update(
        {
            "MW_LNK_PATH": lnk_path,
            "MW_TARGET_PATH": target_path,
            "MW_ARGUMENTS": arguments,
            "MW_WORKDIR": workdir,
            "MW_ICON_PATH": icon_ico,
        }
    )

    ps_exe = shutil.which("powershell.exe") or shutil.which("powershell") or "powershell"
    result = subprocess.run(
        [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded_cmd],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        err_msg = (result.stderr or result.stdout or "Unknown PowerShell error").strip()
        raise RuntimeError(f"Failed to create Windows shortcut '{lnk_path}': {err_msg}")


def _quote_desktop_arg(arg: str) -> str:
    """Escape a single argument for a freedesktop .desktop Exec line."""
    escaped = (
        arg.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "\\$")
        .replace("`", "\\`")
    )
    return f'"{escaped}"'


def _write_linux_desktop_entry(target_file: str, target_dir: str) -> None:
    """Write a freedesktop .desktop launcher using the resolved launch command."""
    icon_path = os.path.join(target_dir, "icon.png")
    cmd = resolve_launch_command(target_dir, system_name="Linux")
    exec_cmd = " ".join(_quote_desktop_arg(part) for part in cmd)
    entry = (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=Multi-Writer\n"
        "Comment=Offline Writing Studio\n"
        f"Exec={exec_cmd} %F\n"
        f"Icon={icon_path}\n"
        "Terminal=false\n"
        "Categories=Office;WordProcessor;\n"
    )
    with open(target_file, "w", encoding="utf-8") as f:
        f.write(entry)
    os.chmod(target_file, 0o755)


def _create_macos_app_launcher(apps_dir: str, target_dir: str) -> str:
    """Create a macOS ~/Applications/Multi-Writer.app launcher bundle."""
    app_bundle = os.path.join(apps_dir, "Multi-Writer.app")
    contents_dir = os.path.join(app_bundle, "Contents")
    macos_dir = os.path.join(contents_dir, "MacOS")
    resources_dir = os.path.join(contents_dir, "Resources")
    os.makedirs(macos_dir, exist_ok=True)
    os.makedirs(resources_dir, exist_ok=True)

    icon_icns = os.path.join(target_dir, "icon.icns")
    if os.path.isfile(icon_icns):
        shutil.copy2(icon_icns, os.path.join(resources_dir, "icon.icns"))

    plist_path = os.path.join(contents_dir, "Info.plist")
    plist_content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "    <key>CFBundleName</key>\n"
        "    <string>Multi-Writer</string>\n"
        "    <key>CFBundleDisplayName</key>\n"
        "    <string>Multi-Writer</string>\n"
        "    <key>CFBundleIdentifier</key>\n"
        "    <string>com.yonatanwolberg.multiwriter</string>\n"
        "    <key>CFBundleVersion</key>\n"
        "    <string>1.4.0</string>\n"
        "    <key>CFBundlePackageType</key>\n"
        "    <string>APPL</string>\n"
        "    <key>CFBundleExecutable</key>\n"
        "    <string>Multi-Writer</string>\n"
        "    <key>CFBundleIconFile</key>\n"
        "    <string>icon.icns</string>\n"
        "</dict>\n"
        "</plist>\n"
    )
    with open(plist_path, "w", encoding="utf-8") as fh:
        fh.write(plist_content)

    cmd = resolve_launch_command(target_dir, system_name="Darwin")
    shell_cmd = " ".join(shlex.quote(part) for part in cmd)
    launcher_bin = os.path.join(macos_dir, "Multi-Writer")
    with open(launcher_bin, "w", encoding="utf-8") as fh:
        fh.write("#!/usr/bin/env bash\n")
        fh.write("set -euo pipefail\n")
        fh.write(f'exec {shell_cmd} "$@"\n')
    os.chmod(launcher_bin, 0o755)
    return app_bundle


def create_desktop_shortcut(target_dir: str) -> None:
    """Create a desktop launcher shortcut on Linux, Windows, or macOS."""
    sys_name = platform.system()
    desktop_dir = os.path.expanduser("~/Desktop")

    if sys_name == "Linux":
        if os.path.isdir(desktop_dir):
            _write_linux_desktop_entry(os.path.join(desktop_dir, "multi-writer.desktop"), target_dir)

    elif sys_name == "Windows":
        if os.path.isdir(desktop_dir):
            _create_windows_lnk(os.path.join(desktop_dir, "Multi-Writer.lnk"), target_dir)

    elif sys_name == "Darwin":
        if os.path.isdir(desktop_dir):
            cmd = resolve_launch_command(target_dir, system_name="Darwin")
            shell_cmd = " ".join(shlex.quote(part) for part in cmd)
            launcher = os.path.join(desktop_dir, "Multi-Writer.command")
            with open(launcher, "w", encoding="utf-8") as f:
                f.write("#!/usr/bin/env bash\n")
                f.write("set -euo pipefail\n")
                f.write(f'exec {shell_cmd} "$@"\n')
            os.chmod(launcher, 0o755)


def create_menu_shortcut(target_dir: str) -> None:
    """Create an Applications / Start Menu shortcut on Linux, Windows, or macOS."""
    sys_name = platform.system()

    if sys_name == "Linux":
        menu_dir = os.path.expanduser("~/.local/share/applications")
        os.makedirs(menu_dir, exist_ok=True)
        _write_linux_desktop_entry(os.path.join(menu_dir, "multi-writer.desktop"), target_dir)

    elif sys_name == "Windows":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            programs_dir = os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs")
            os.makedirs(programs_dir, exist_ok=True)
            _create_windows_lnk(os.path.join(programs_dir, "Multi-Writer.lnk"), target_dir)

    elif sys_name == "Darwin":
        apps_dir = os.path.expanduser("~/Applications")
        os.makedirs(apps_dir, exist_ok=True)
        _create_macos_app_launcher(apps_dir, target_dir)


def _setup_isolated_venv(target_dir: str, notify) -> str:
    """Create `target_dir/.venv` and install Multi-Writer dependencies when no bundled binary exists."""
    venv_dir = os.path.join(target_dir, ".venv")
    notify(70, "Creating isolated Python virtual environment (.venv)...")
    venv_proc = subprocess.run(
        [sys.executable, "-m", "venv", venv_dir],
        check=False,
        capture_output=True,
        text=True,
    )
    if venv_proc.returncode != 0:
        err = (venv_proc.stderr or venv_proc.stdout or "Unknown venv error").strip()
        raise RuntimeError(f"Failed to create virtual environment at '{venv_dir}': {err}")

    if platform.system() == "Windows":
        venv_python = os.path.join(venv_dir, "Scripts", "python.exe")
    else:
        venv_python = os.path.join(venv_dir, "bin", "python")

    if not os.path.isfile(venv_python):
        raise RuntimeError(f"Virtual environment created, but Python interpreter was not found at '{venv_python}'.")

    req_file = os.path.join(target_dir, "requirements.txt")
    if os.path.isfile(req_file):
        notify(76, "Installing dependencies into isolated .venv...")
        req_proc = subprocess.run(
            [venv_python, "-m", "pip", "install", "-r", req_file],
            check=False,
            capture_output=True,
            text=True,
        )
        if req_proc.returncode != 0:
            err = (req_proc.stderr or req_proc.stdout or "Unknown pip error").strip()
            raise RuntimeError(f"Failed to install dependencies from requirements.txt: {err}")

    if os.path.isfile(os.path.join(target_dir, "pyproject.toml")) or os.path.isfile(
        os.path.join(target_dir, "setup.py")
    ):
        notify(82, "Registering Multi-Writer package in isolated .venv...")
        pkg_proc = subprocess.run(
            [venv_python, "-m", "pip", "install", "--no-deps", "-e", target_dir],
            check=False,
            capture_output=True,
            text=True,
        )
        if pkg_proc.returncode != 0:
            err = (pkg_proc.stderr or pkg_proc.stdout or "Unknown pip editable install error").strip()
            raise RuntimeError(f"Failed to install Multi-Writer package into .venv: {err}")

    return venv_python


def perform_installation(
    src_dir: str,
    target_dir: str,
    create_desktop: bool,
    create_menu: bool,
    progress_callback=None,
    setup_venv: bool = True,
) -> None:
    """Execute verified non-overlapping file copying, optional .venv setup, and shortcut registration."""

    def notify(pct: int, msg: str) -> None:
        if progress_callback:
            progress_callback(pct, msg)

    src_dir = os.path.abspath(os.path.expanduser(src_dir))
    target_dir = os.path.abspath(os.path.expanduser(target_dir))

    notify(5, "Validating destination directory and disk space...")
    _validate_non_overlapping_paths(src_dir, target_dir)

    required_bytes = estimate_required_space_bytes(src_dir)
    free_bytes = get_free_disk_space_bytes(target_dir)
    if free_bytes < required_bytes:
        raise OSError(
            f"Insufficient disk space at '{target_dir}': "
            f"{_format_bytes(free_bytes)} available, {_format_bytes(required_bytes)} required."
        )

    notify(15, "Preparing target directory...")
    os.makedirs(target_dir, exist_ok=True)

    notify(30, "Copying application packages (multi_writer & multiwriter)...")
    ignore_pyc = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")
    for pkg in INSTALL_PACKAGES:
        pkg_src = os.path.join(src_dir, pkg)
        pkg_dst = os.path.join(target_dir, pkg)
        if os.path.isdir(pkg_src):
            if os.path.exists(pkg_dst):
                shutil.rmtree(pkg_dst)
            shutil.copytree(pkg_src, pkg_dst, ignore=ignore_pyc)

    notify(45, "Copying packaging metadata, licenses, and launcher files...")
    for fname in INSTALL_FILES:
        src_item = os.path.join(src_dir, fname)
        dst_item = os.path.join(target_dir, fname)
        if os.path.isfile(src_item):
            shutil.copy2(src_item, dst_item)
        elif os.path.isdir(src_item):
            if os.path.exists(dst_item):
                shutil.rmtree(dst_item)
            shutil.copytree(src_item, dst_item)

    notify(60, "Configuring bundled executable (if present)...")
    dist_bin = os.path.join(src_dir, "dist", "Multi-Writer")
    dist_app = os.path.join(src_dir, "dist", "Multi-Writer.app")
    has_bundled_bin = False
    if os.path.isdir(dist_bin):
        dist_dst = os.path.join(target_dir, "bin")
        if os.path.exists(dist_dst):
            shutil.rmtree(dist_dst)
        shutil.copytree(dist_bin, dist_dst)
        has_bundled_bin = True
    elif os.path.isdir(dist_app):
        dist_dst = os.path.join(target_dir, "bin", "Multi-Writer.app")
        os.makedirs(os.path.dirname(dist_dst), exist_ok=True)
        if os.path.exists(dist_dst):
            shutil.rmtree(dist_dst)
        shutil.copytree(dist_app, dist_dst)
        has_bundled_bin = True

    if setup_venv and not has_bundled_bin:
        _setup_isolated_venv(target_dir, notify)
    elif not setup_venv:
        notify(75, "Skipping virtual environment setup (--no-venv)...")

    notify(90, "Creating shortcuts...")
    if create_desktop:
        create_desktop_shortcut(target_dir)

    if create_menu:
        create_menu_shortcut(target_dir)

    notify(100, "Installation complete!")


def _has_existing_installation(install_dir: str) -> bool:
    """Return True if `install_dir` appears to contain an existing Multi-Writer installation."""
    if not install_dir or not os.path.isdir(install_dir):
        return False
    markers = (
        os.path.join(install_dir, "run.py"),
        os.path.join(install_dir, "bin", "Multi-Writer"),
        os.path.join(install_dir, "bin", "Multi-Writer.exe"),
        os.path.join(install_dir, "Multi-Writer"),
        os.path.join(install_dir, "Multi-Writer.exe"),
        os.path.join(install_dir, "multi_writer"),
    )
    return any(os.path.exists(marker) for marker in markers)


def _stop_running_multi_writer_processes(system_name: Optional[str] = None) -> List[int]:
    """Gracefully terminate running Multi-Writer or bundled ollama processes (never self/parent)."""
    stopped: List[int] = []
    sys_name = system_name or platform.system()
    self_pid = os.getpid()
    parent_pid = os.getppid() if hasattr(os, "getppid") else 0

    if sys_name == "Windows":
        ps_exe = shutil.which("powershell.exe") or shutil.which("powershell")
        if ps_exe:
            stop_script = (
                "$ErrorActionPreference = 'SilentlyContinue'\n"
                "Get-Process -Name 'Multi-Writer' | ForEach-Object {\n"
                "    Stop-Process -Id $_.Id -Force\n"
                "    Write-Output $_.Id\n"
                "}\n"
                "Get-CimInstance Win32_Process | Where-Object {\n"
                "    $_.ProcessId -ne $PID -and $_.CommandLine -and (\n"
                "        (($_.Name -match '^pythonw?(\\.exe)?$') -and ($_.CommandLine -match 'Multi-Writer[\\\\/]+run\\.py')) -or\n"
                "        (($_.Name -match '^ollama(\\.exe)?$') -and (($_.ExecutablePath -match 'Multi-Writer|ollama_bundle') -or ($_.CommandLine -match 'Multi-Writer|ollama_bundle')))\n"
                "    )\n"
                "} | ForEach-Object {\n"
                "    Stop-Process -Id $_.ProcessId -Force\n"
                "    Write-Output $_.ProcessId\n"
                "}\n"
            )
            encoded = _encode_powershell_command(stop_script)
            try:
                res = subprocess.run(
                    [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                for line in (res.stdout or "").splitlines():
                    if line.strip().isdigit():
                        pid_val = int(line.strip())
                        if pid_val not in (self_pid, parent_pid):
                            stopped.append(pid_val)
            except Exception as exc:
                log_suppressed(_logger, "Windows process stop sweep failed during uninstall", exc)
        return stopped

    # POSIX (Linux / macOS)
    ps_bin = shutil.which("ps")
    if not ps_bin:
        return stopped
    try:
        proc = subprocess.run(
            [ps_bin, "-eo", "pid=,args="],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0:
            return stopped
        for line in (proc.stdout or "").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            parts = stripped.split(None, 1)
            if len(parts) < 2 or not parts[0].isdigit():
                continue
            pid = int(parts[0])
            cmd_line = parts[1]
            if pid in (self_pid, parent_pid):
                continue
            low_cmd = cmd_line.lower()
            if "uninstall" in low_cmd or "installer_gui.py" in low_cmd:
                continue
            is_mw = (
                "multi-writer/run.py" in low_cmd
                or "multi_writer/run.py" in low_cmd
                or low_cmd.endswith("/multi-writer")
                or "/multi-writer " in low_cmd
                or ("ollama_bundle" in low_cmd and "ollama" in low_cmd)
            )
            if is_mw:
                try:
                    os.kill(pid, signal.SIGTERM)
                    stopped.append(pid)
                except OSError as kill_exc:
                    log_suppressed(_logger, f"Failed sending SIGTERM to PID {pid} during uninstall", kill_exc)
    except Exception as exc:
        log_suppressed(_logger, "POSIX process inspection failed during uninstall", exc)
    return stopped


def _delete_windows_hkcu_subkey_tree(winreg_mod: Any, root_key: Any, subkey: str) -> bool:
    """Recursively delete a per-user HKCU subkey tree via `winreg`; returns True if deleted."""
    try:
        with winreg_mod.OpenKey(root_key, subkey, 0, winreg_mod.KEY_ALL_ACCESS) as handle:
            while True:
                try:
                    child_name = winreg_mod.EnumKey(handle, 0)
                except OSError:
                    break
                _delete_windows_hkcu_subkey_tree(winreg_mod, root_key, f"{subkey}\\{child_name}")
        winreg_mod.DeleteKey(root_key, subkey)
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        log_suppressed(_logger, f"Failed deleting HKCU\\{subkey} via winreg", exc)
        return False


def _clean_windows_hkcu_registry_keys(system_name: Optional[str] = None) -> List[str]:
    """Delete per-user Multi-Writer HKCU uninstall and QSettings registry keys on Windows."""
    removed_keys: List[str] = []
    sys_name = system_name or platform.system()
    if sys_name != "Windows":
        return removed_keys

    subkeys = (
        r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Multi-Writer",
        r"Software\MultiWriterStudio\Multi-Writer",
        r"Software\MultiWriterStudio",
    )
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        winreg = None

    if winreg is not None:
        for subkey in subkeys:
            if _delete_windows_hkcu_subkey_tree(winreg, winreg.HKEY_CURRENT_USER, subkey):
                removed_keys.append(f"HKCU\\{subkey}")
        return removed_keys

    reg_exe = shutil.which("reg.exe") or shutil.which("reg")
    if reg_exe:
        for subkey in subkeys:
            full_key = f"HKCU\\{subkey}"
            try:
                res = subprocess.run(
                    [reg_exe, "delete", full_key, "/f"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if res.returncode == 0:
                    removed_keys.append(full_key)
            except Exception as exc:
                log_suppressed(_logger, f"Failed deleting registry key {full_key} via reg.exe", exc)
    return removed_keys


def perform_clean_uninstall(
    install_dir: str,
    *,
    remove_caches: bool = True,
    purge_user_data: bool = False,
    home_dir: Optional[str] = None,
    appdata_dir: Optional[str] = None,
    localappdata_dir: Optional[str] = None,
    stop_processes: Optional[bool] = None,
    clean_registry: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Cleanly uninstall Multi-Writer application files, shortcuts, tex_bundle,
    Ollama caches, running processes, and Windows HKCU registry keys while
    preserving user manuscripts in Documents/Multi-Writer Projects unless
    `purge_user_data=True`.

    Optional `home_dir`, `appdata_dir`, and `localappdata_dir` overrides allow
    hermetic testing inside temporary directories without touching host paths.
    """
    removed: List[str] = []
    preserved: List[str] = []
    errors: List[str] = []

    is_hermetic = home_dir is not None
    should_stop_procs = (not is_hermetic) if stop_processes is None else bool(stop_processes)
    should_clean_reg = (not is_hermetic) if clean_registry is None else bool(clean_registry)

    stopped_pids: List[int] = _stop_running_multi_writer_processes() if should_stop_procs else []
    registry_removed: List[str] = []

    effective_home = (
        os.path.abspath(os.path.expanduser(home_dir))
        if home_dir is not None
        else os.path.abspath(os.path.expanduser("~"))
    )
    effective_appdata = (
        os.path.abspath(os.path.expanduser(appdata_dir))
        if appdata_dir is not None
        else (os.path.abspath(os.environ["APPDATA"]) if (home_dir is None and os.environ.get("APPDATA")) else "")
    )
    effective_localappdata = (
        os.path.abspath(os.path.expanduser(localappdata_dir))
        if localappdata_dir is not None
        else (
            os.path.abspath(os.environ["LOCALAPPDATA"])
            if (home_dir is None and os.environ.get("LOCALAPPDATA"))
            else ""
        )
    )

    def _safe_delete(target_path: str) -> None:
        if not target_path:
            return
        abs_target = os.path.abspath(os.path.expanduser(target_path))
        # Refuse to delete filesystem root or the entire home directory
        if abs_target in (os.path.abspath(os.sep), effective_home):
            errors.append(f"Refused to delete protected path: {abs_target}")
            return
        if not os.path.lexists(abs_target):
            return
        try:
            if os.path.isdir(abs_target) and not os.path.islink(abs_target):
                shutil.rmtree(abs_target)
            else:
                os.unlink(abs_target)
            removed.append(abs_target)
        except OSError as exc:
            errors.append(f"{abs_target}: {exc}")

    # 1. Remove installation directory (preserving an embedded Projects/ folder unless purging)
    if install_dir and str(install_dir).strip():
        abs_install = os.path.abspath(os.path.expanduser(install_dir))
        if abs_install not in (os.path.abspath(os.sep), effective_home) and os.path.lexists(abs_install):
            embedded_projects = os.path.join(abs_install, "Projects")
            if not purge_user_data and os.path.isdir(embedded_projects):
                for entry in os.listdir(abs_install):
                    if entry.lower() == "projects":
                        continue
                    _safe_delete(os.path.join(abs_install, entry))
                preserved.append(os.path.abspath(embedded_projects))
            else:
                _safe_delete(abs_install)

    # 2. Remove shortcuts, icons, and launcher wrappers across Linux/macOS/Windows
    shortcut_targets = [
        os.path.join(effective_home, ".local", "share", "applications", "multi-writer.desktop"),
        os.path.join(effective_home, "Desktop", "multi-writer.desktop"),
        os.path.join(effective_home, ".local", "bin", "multi-writer"),
        os.path.join(effective_home, ".local", "bin", "uninstall-multi-writer"),
        os.path.join(effective_home, "Applications", "Multi-Writer.app"),
        os.path.join(effective_home, "Desktop", "Multi-Writer.command"),
        os.path.join(effective_home, "Desktop", "Multi-Writer.lnk"),
    ]
    icon_pattern = os.path.join(
        effective_home, ".local", "share", "icons", "hicolor", "*", "apps", "multi-writer.png"
    )
    shortcut_targets.extend(sorted(glob.glob(icon_pattern)))

    if effective_appdata:
        start_programs = os.path.join(effective_appdata, "Microsoft", "Windows", "Start Menu", "Programs")
        shortcut_targets.extend(
            [
                os.path.join(start_programs, "Multi-Writer.lnk"),
                os.path.join(start_programs, "Uninstall Multi-Writer.lnk"),
                os.path.join(start_programs, "Multi-Writer"),
            ]
        )

    for target in shortcut_targets:
        _safe_delete(target)

    # 3. Remove application caches, offline AI bundles/models & config metadata (never user manuscripts)
    if remove_caches:
        cache_targets = [
            os.path.join(effective_home, ".config", "MultiWriterStudio"),
            os.path.join(effective_home, ".config", "Multi-Writer"),
            os.path.join(effective_home, ".cache", "MultiWriterStudio"),
            os.path.join(effective_home, ".cache", "Multi-Writer"),
            os.path.join(effective_home, ".local", "share", "MultiWriterStudio"),
            os.path.join(effective_home, ".local", "share", "multi-writer", "ollama_models"),
            os.path.join(effective_home, ".local", "share", "multi-writer", "ollama_bundle"),
            os.path.join(effective_home, ".local", "share", "multi-writer", "tex_bundle"),
            os.path.join(effective_home, ".local", "share", "Multi-Writer", "ollama_models"),
            os.path.join(effective_home, ".local", "share", "Multi-Writer", "ollama_bundle"),
            os.path.join(effective_home, ".local", "share", "Multi-Writer", "tex_bundle"),
            os.path.join(effective_home, ".local", "share", "Multi-Writer"),
            os.path.join(effective_home, "Applications", "Multi-Writer", "ollama_bundle"),
            os.path.join(effective_home, "Applications", "Multi-Writer", "tex_bundle"),
            os.path.join(effective_home, "Library", "Application Support", "MultiWriterStudio"),
            os.path.join(effective_home, "Library", "Application Support", "Multi-Writer", "ollama_models"),
            os.path.join(effective_home, "Library", "Application Support", "Multi-Writer", "ollama_bundle"),
            os.path.join(effective_home, "Library", "Application Support", "Multi-Writer", "tex_bundle"),
            os.path.join(effective_home, "Library", "Application Support", "Multi-Writer"),
            os.path.join(effective_home, "Library", "Caches", "MultiWriterStudio"),
            os.path.join(effective_home, "Library", "Caches", "Multi-Writer"),
            os.path.join(effective_home, "Library", "Preferences", "com.multiwriterstudio.Multi-Writer.plist"),
            os.path.join(effective_home, "Library", "Preferences", "com.yonatanwolberg.multiwriter.plist"),
            os.path.join(
                effective_home,
                "Library",
                "Saved Application State",
                "com.multiwriterstudio.Multi-Writer.savedState",
            ),
            os.path.join(
                effective_home,
                "Library",
                "Saved Application State",
                "com.yonatanwolberg.multiwriter.savedState",
            ),
        ]
        if effective_localappdata:
            cache_targets.extend(
                [
                    os.path.join(effective_localappdata, "MultiWriterStudio"),
                    os.path.join(effective_localappdata, "Multi-Writer", "ollama_models"),
                    os.path.join(effective_localappdata, "Multi-Writer", "ollama_bundle"),
                    os.path.join(effective_localappdata, "Multi-Writer", "tex_bundle"),
                    os.path.join(effective_localappdata, "Programs", "Multi-Writer", "ollama_bundle"),
                    os.path.join(effective_localappdata, "Programs", "Multi-Writer", "ollama_models"),
                    os.path.join(effective_localappdata, "Programs", "Multi-Writer", "tex_bundle"),
                ]
            )
        if effective_appdata:
            cache_targets.extend(
                [
                    os.path.join(effective_appdata, "MultiWriterStudio"),
                    os.path.join(effective_appdata, "Multi-Writer"),
                ]
            )
        for target in cache_targets:
            _safe_delete(target)

    # 4. Clean per-user Windows HKCU registry entries (Uninstall & Qt QSettings)
    if should_clean_reg:
        registry_removed = _clean_windows_hkcu_registry_keys()

    # 5. Handle user manuscript directories (preserved by default; deleted only if purge_user_data=True)
    user_data_dirs = [
        os.path.join(effective_home, "Documents", "Multi-Writer Projects"),
        os.path.join(effective_home, "Multi-Writer Projects"),
        os.path.join(effective_home, ".multi_writer"),
    ]
    if effective_localappdata:
        user_data_dirs.append(os.path.join(effective_localappdata, "Multi-Writer", "Projects"))

    for data_dir in user_data_dirs:
        abs_data = os.path.abspath(data_dir)
        if os.path.lexists(abs_data):
            if purge_user_data:
                _safe_delete(abs_data)
            elif abs_data not in preserved:
                preserved.append(abs_data)

    return {
        "removed": removed,
        "preserved": preserved,
        "errors": errors,
        "registry_removed": registry_removed,
        "stopped_pids": stopped_pids,
    }


class InstallWorker(QThread):
    progress = pyqtSignal(int, str)
    finished = pyqtSignal(bool, str)

    def __init__(
        self,
        src_dir: str,
        target_dir: str,
        create_desktop: bool,
        create_menu: bool,
        setup_venv: bool = True,
    ):
        super().__init__()
        self.src_dir = src_dir
        self.target_dir = target_dir
        self.create_desktop = create_desktop
        self.create_menu = create_menu
        self.setup_venv = setup_venv

    def run(self):
        try:
            perform_installation(
                self.src_dir,
                self.target_dir,
                self.create_desktop,
                self.create_menu,
                lambda pct, msg: self.progress.emit(pct, msg),
                setup_venv=self.setup_venv,
            )
            self.finished.emit(True, "Multi-Writer has been successfully installed on your computer.")
        except Exception as exc:
            self.finished.emit(False, str(exc))


class WelcomePage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Welcome to Multi-Writer Setup Wizard")

        layout = QVBoxLayout(self)
        layout.setSpacing(14)

        icon_label = QLabel()
        icon_path = os.path.join(os.path.dirname(__file__), "icon.png")
        if os.path.exists(icon_path):
            pix = QPixmap(icon_path).scaled(
                96,
                96,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            icon_label.setPixmap(pix)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(icon_label)

        title = QLabel("<h2>Install Multi-Writer v1.4.0</h2>")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        desc = QLabel(
            "Multi-Writer is an offline academic and creative writing studio uniting:\n\n"
            "• <b>Dual-Engine LaTeX ↔ Word (DOCX)</b>: ISO/IEC 29500 OpenXML & OMML math\n"
            "• <b>Overleaf / Markdown Studio</b>: Live split-pane editing & templates\n"
            "• <b>Scrivener & Plottr</b>: Binder, Corkboard, Outliner & 2D timeline matrix\n"
            "• <b>Zotero & Mendeley</b>: Offline BibTeX reference manager\n"
            "• <b>Security Vault</b>: AES-256-GCM encrypted project archives\n\n"
            "Click <b>Next</b> to proceed with the installation."
        )
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self._existing_install_dir = get_default_install_dir()
        if _has_existing_installation(self._existing_install_dir):
            self.existing_lbl = QLabel(
                f"<i>Existing installation detected at: {self._existing_install_dir}</i>"
            )
            self.existing_lbl.setWordWrap(True)
            layout.addWidget(self.existing_lbl)

            self.btn_uninstall = QPushButton("Clean Uninstall Existing Multi-Writer...")
            self.btn_uninstall.clicked.connect(self._on_uninstall_clicked)
            layout.addWidget(self.btn_uninstall)

    def _on_uninstall_clicked(self):
        reply = QMessageBox.question(
            self,
            "Confirm Clean Uninstall",
            f"Remove Multi-Writer from:\n{self._existing_install_dir}\n\n"
            "App files, shortcuts, and caches will be deleted.\n"
            "Your manuscripts in Documents/Multi-Writer Projects will be preserved safely.",
        )
        if reply == QMessageBox.StandardButton.Yes:
            report = perform_clean_uninstall(
                self._existing_install_dir,
                remove_caches=True,
                purge_user_data=False,
            )
            if report["errors"]:
                QMessageBox.warning(
                    self,
                    "Uninstall Completed with Warnings",
                    "Removed items, with warnings:\n" + "\n".join(report["errors"]),
                )
            else:
                QMessageBox.information(
                    self,
                    "Clean Uninstall Complete",
                    f"Removed {len(report['removed'])} item(s). "
                    "Your manuscripts in Documents/Multi-Writer Projects remain safe.",
                )


class DirectoryPage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Select Installation Folder")
        self.setSubTitle("Choose a directory separate from the source repository.")

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("<b>Destination Folder:</b>"))
        path_box = QHBoxLayout()

        self._src_dir = os.path.abspath(os.path.dirname(__file__))
        self.path_in = QLineEdit(get_default_install_dir())
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse)
        path_box.addWidget(self.path_in)
        path_box.addWidget(btn_browse)
        layout.addLayout(path_box)

        self.space_lbl = QLabel("")
        self.space_lbl.setStyleSheet("color: #64748b; margin-top: 10px;")
        layout.addWidget(self.space_lbl)

        self.path_in.textChanged.connect(self._update_space_label)
        self._update_space_label()

        layout.addStretch()
        self.registerField("install_dir*", self.path_in)

    def _update_space_label(self, *_args):
        target = self.path_in.text().strip()
        try:
            req_bytes = estimate_required_space_bytes(self._src_dir)
            free_bytes = get_free_disk_space_bytes(target)
            self.space_lbl.setText(
                f"Space required: ~{_format_bytes(req_bytes)}\n"
                f"Space available: {_format_bytes(free_bytes)}"
            )
        except OSError as exc:
            self.space_lbl.setText(f"Unable to read disk usage: {exc}")

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Select Install Directory", self.path_in.text())
        if d:
            self.path_in.setText(d)
            self._update_space_label()

    def validatePage(self) -> bool:
        """Validate destination path overlap and free disk space before advancing to installation."""
        target = self.path_in.text().strip()
        try:
            _validate_non_overlapping_paths(self._src_dir, target)
            required_bytes = estimate_required_space_bytes(self._src_dir)
            free_bytes = get_free_disk_space_bytes(target)
            if free_bytes < required_bytes:
                raise OSError(
                    f"Insufficient disk space at '{target}': "
                    f"{_format_bytes(free_bytes)} available, {_format_bytes(required_bytes)} required."
                )
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Invalid Installation Folder", str(exc))
            return False
        return True


class OptionsPage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Select Additional Shortcuts")
        self.setSubTitle("Configure desktop integration.")

        layout = QVBoxLayout(self)

        self.cb_desktop = QCheckBox("Create a Desktop Shortcut with Multi-Writer icon")
        self.cb_desktop.setChecked(True)
        layout.addWidget(self.cb_desktop)

        self.cb_menu = QCheckBox("Add Multi-Writer to Start Menu / Applications Menu")
        self.cb_menu.setChecked(True)
        layout.addWidget(self.cb_menu)

        layout.addStretch()


class InstallProgressPage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Installing Multi-Writer")
        self.setSubTitle("Please wait while setup copies files to your computer.")

        layout = QVBoxLayout(self)
        self.status_lbl = QLabel("Initializing setup...")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)

        layout.addWidget(self.status_lbl)
        layout.addWidget(self.progress_bar)
        layout.addStretch()

        self.worker = None
        self.is_done = False

    def initializePage(self):
        # Reset completion state so navigating Back -> Next cleanly retries after an error
        self.is_done = False
        self.progress_bar.setValue(0)
        self.status_lbl.setText("Initializing setup...")
        if hasattr(self, "completeChanged"):
            self.completeChanged.emit()

        wizard = self.wizard()
        target = wizard.dir_page.path_in.text()
        desktop = wizard.options_page.cb_desktop.isChecked()
        menu = wizard.options_page.cb_menu.isChecked()
        setup_venv = getattr(wizard, "setup_venv", True)

        src_dir = os.path.abspath(os.path.dirname(__file__))

        self.worker = InstallWorker(src_dir, target, desktop, menu, setup_venv=setup_venv)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _on_progress(self, val, msg):
        self.progress_bar.setValue(val)
        self.status_lbl.setText(msg)

    def _on_finished(self, success, msg):
        self.is_done = success
        if success:
            self.status_lbl.setText("<b>Installation completed successfully!</b>")
            self.completeChanged.emit()
        else:
            self.status_lbl.setText(f"<b>Installation failed:</b> {msg}")
            QMessageBox.critical(self, "Error", f"Installation encountered an error:\n{msg}")

    def isComplete(self):
        return self.is_done


class FinishPage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Completing Multi-Writer Setup")

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("<h3>Installation Succeeded!</h3>"))
        layout.addWidget(QLabel("Multi-Writer has been installed and configured on your system."))

        self.cb_launch = QCheckBox("Launch Multi-Writer now")
        self.cb_launch.setChecked(True)
        layout.addWidget(self.cb_launch)
        layout.addStretch()

    def launch_installed_app(self, target_dir: Optional[str] = None):
        """Launch installed Multi-Writer using resolved command and safe user projects CWD."""
        if target_dir is None:
            wizard = self.wizard()
            target_dir = wizard.dir_page.path_in.text() if wizard else ""
        if not target_dir or not str(target_dir).strip():
            return None
        cmd = resolve_launch_command(target_dir)
        if not cmd:
            return None
        check_target = cmd[-1] if len(cmd) > 1 else cmd[0]
        if not os.path.exists(check_target):
            return None
        launch_cwd = get_default_user_projects_dir()
        return subprocess.Popen(cmd, cwd=launch_cwd)


class MultiWriterSetupWizard(QWizard):
    def __init__(self, parent=None, setup_venv: bool = True):
        super().__init__(parent)
        self.setup_venv = setup_venv
        self.setWindowTitle("Multi-Writer Setup Wizard")
        self.resize(600, 440)

        icon_path = os.path.join(os.path.dirname(__file__), "icon.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.welcome_page = WelcomePage(self)
        self.dir_page = DirectoryPage(self)
        self.options_page = OptionsPage(self)
        self.progress_page = InstallProgressPage(self)
        self.finish_page = FinishPage(self)

        self.addPage(self.welcome_page)
        self.addPage(self.dir_page)
        self.addPage(self.options_page)
        self.addPage(self.progress_page)
        self.addPage(self.finish_page)


def cli_installer(setup_venv: bool = True) -> int:
    """Text-based interactive setup wizard fallback when GUI is unavailable."""
    print("=" * 60)
    print("Multi-Writer v1.4.0 Setup Wizard")
    print("=" * 60)

    src_dir = os.path.abspath(os.path.dirname(__file__))
    default_dir = get_default_install_dir()

    req_bytes = estimate_required_space_bytes(src_dir)
    free_bytes = get_free_disk_space_bytes(default_dir)
    print(f"\nDefault install folder: {default_dir}")
    print(f"Estimated space required: ~{_format_bytes(req_bytes)} (available: {_format_bytes(free_bytes)})")

    try:
        user_dir = input("Enter target folder (press Enter for default): ").strip()
    except (EOFError, KeyboardInterrupt):
        user_dir = ""
    target_dir = user_dir if user_dir else default_dir

    try:
        resp_dt = input("Create Desktop Shortcut? [Y/n]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        resp_dt = "y"
    create_dt = resp_dt != "n"

    try:
        resp_mn = input("Add to Applications / Start Menu? [Y/n]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        resp_mn = "y"
    create_mn = resp_mn != "n"

    print("\nStarting installation...")
    try:
        perform_installation(
            src_dir,
            target_dir,
            create_dt,
            create_mn,
            lambda pct, msg: print(f"[{pct}%] {msg}"),
            setup_venv=setup_venv,
        )
        launch_cmd = resolve_launch_command(target_dir)
        rendered_cmd = " ".join(f'"{part}"' if " " in part else part for part in launch_cmd)
        print("\nMulti-Writer was successfully installed!")
        print(f"Location: {target_dir}")
        print(f"Run command: {rendered_cmd}\n")
        return 0
    except Exception as exc:
        print(f"\n[ERROR] Installation failed: {exc}", file=sys.stderr)
        return 1


def cli_uninstaller(
    target_dir: Optional[str] = None,
    purge_user_data: bool = False,
    assume_yes: bool = False,
) -> int:
    """Command-line clean uninstaller wrapper around `perform_clean_uninstall`."""
    install_dir = target_dir or get_default_install_dir()
    print("=" * 60)
    print("Multi-Writer v1.4.0 Clean Uninstaller")
    print("=" * 60)
    print(f"\nTarget install directory: {install_dir}")
    print(f"Purge user manuscripts: {'YES' if purge_user_data else 'NO (preserved safely)'}")

    if not assume_yes:
        try:
            confirm = input("Proceed with clean uninstall? [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            confirm = "n"
        if confirm not in ("y", "yes"):
            print("Uninstall cancelled.")
            return 0

    report = perform_clean_uninstall(
        install_dir,
        remove_caches=True,
        purge_user_data=purge_user_data,
    )
    for item in report["removed"]:
        print(f"  [removed]   {item}")
    for item in report["preserved"]:
        print(f"  [preserved] {item}")
    for err in report["errors"]:
        print(f"  [error]     {err}", file=sys.stderr)

    if report["errors"]:
        return 1
    print("\nMulti-Writer has been cleanly uninstalled.")
    return 0


def tk_gui_installer(setup_venv: bool = True) -> int:
    """Lightweight stdlib Tkinter graphical fallback wizard when neither PySide6 nor PyQt6 is installed."""
    import tkinter as tk
    from tkinter import filedialog, messagebox

    root = tk.Tk()
    root.title("Multi-Writer v1.4.0 Setup Wizard")
    root.geometry("540x290")
    root.resizable(False, False)

    result_code = [0]
    default_dir = get_default_install_dir()
    path_var = tk.StringVar(value=default_dir)
    desktop_var = tk.BooleanVar(value=True)
    menu_var = tk.BooleanVar(value=True)
    status_var = tk.StringVar(value="Choose destination folder and click Install.")

    tk.Label(root, text="Multi-Writer Studio v1.4.0 Setup", font=("TkDefaultFont", 13, "bold")).pack(
        anchor="w", padx=16, pady=(14, 4)
    )
    tk.Label(root, text="Destination Folder (rootless, no admin required):").pack(anchor="w", padx=16)

    row = tk.Frame(root)
    row.pack(fill="x", padx=16, pady=6)
    tk.Entry(row, textvariable=path_var).pack(side="left", fill="x", expand=True)

    def _browse():
        chosen = filedialog.askdirectory(initialdir=path_var.get() or default_dir)
        if chosen:
            path_var.set(chosen)

    tk.Button(row, text="Browse...", command=_browse).pack(side="left", padx=(6, 0))
    tk.Checkbutton(root, text="Create Desktop Shortcut", variable=desktop_var).pack(anchor="w", padx=16)
    tk.Checkbutton(root, text="Create Start Menu / Applications Shortcut", variable=menu_var).pack(anchor="w", padx=16)
    tk.Label(root, textvariable=status_var, fg="#334155").pack(anchor="w", padx=16, pady=(10, 6))

    def _run_install():
        target = path_var.get().strip() or default_dir
        status_var.set("Installing Multi-Writer...")
        root.update_idletasks()
        try:
            perform_installation(
                src_dir=os.path.dirname(os.path.abspath(__file__)),
                target_dir=target,
                create_desktop=desktop_var.get(),
                create_menu=menu_var.get(),
                setup_venv=setup_venv,
                progress_callback=lambda pct, msg: (status_var.set(f"[{pct}%] {msg}"), root.update_idletasks()),
            )
            messagebox.showinfo("Multi-Writer Installed", f"Successfully installed Multi-Writer to:\n{target}")
            result_code[0] = 0
            root.destroy()
        except Exception as exc:
            messagebox.showerror("Installation Failed", str(exc))
            status_var.set(f"Error: {exc}")
            result_code[0] = 1

    btns = tk.Frame(root)
    btns.pack(fill="x", padx=16, pady=(8, 12))
    tk.Button(btns, text="Cancel", command=root.destroy).pack(side="right", padx=(6, 0))
    tk.Button(btns, text="Install", command=_run_install).pack(side="right")

    root.mainloop()
    return result_code[0]


def main() -> None:
    if "-h" in sys.argv or "--help" in sys.argv:
        print("Multi-Writer Setup Wizard")
        print("Usage:")
        print("  python installer_gui.py                 Launch Graphical Setup Wizard (PySide6, PyQt6, or tkinter)")
        print("  python installer_gui.py --cli           Run interactive Command-Line Setup Wizard")
        print("  python installer_gui.py --no-venv       Skip isolated .venv creation/pip install")
        print("  python installer_gui.py --uninstall     Cleanly uninstall Multi-Writer (preserves manuscripts)")
        print("  python installer_gui.py --uninstall --purge-user-data --yes")
        print("  python installer_gui.py --help          Show this help message")
        return

    if "--uninstall" in sys.argv:
        purge_user_data = "--purge-user-data" in sys.argv
        assume_yes = "--yes" in sys.argv or "-y" in sys.argv
        target_override = None
        if "--target-dir" in sys.argv:
            idx = sys.argv.index("--target-dir")
            if idx + 1 < len(sys.argv):
                target_override = sys.argv[idx + 1]
        sys.exit(
            cli_uninstaller(
                target_dir=target_override,
                purge_user_data=purge_user_data,
                assume_yes=assume_yes,
            )
        )

    setup_venv = "--no-venv" not in sys.argv

    if "--cli" in sys.argv:
        sys.exit(cli_installer(setup_venv=setup_venv))

    if not HAS_PYQT:
        has_display = (
            sys.platform in ("win32", "darwin")
            or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        )
        if HAS_TKINTER and has_display:
            try:
                sys.exit(tk_gui_installer(setup_venv=setup_venv))
            except Exception as exc:
                log_suppressed(_logger, "Tkinter fallback wizard failed; falling back to CLI installer", exc)
        print("[INFO] PySide6/PyQt6 GUI environment not detected.")
        print("[INFO] Starting interactive Command-Line Setup Wizard...\n")
        sys.exit(cli_installer(setup_venv=setup_venv))

    app = QApplication(sys.argv)
    wizard = MultiWriterSetupWizard(setup_venv=setup_venv)
    wizard.show()
    res = wizard.exec()

    if res == QWizard.DialogCode.Accepted and wizard.finish_page.cb_launch.isChecked():
        target_dir = wizard.dir_page.path_in.text()
        wizard.finish_page.launch_installed_app(target_dir)


if __name__ == "__main__":
    main()
