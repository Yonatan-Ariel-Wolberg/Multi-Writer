#!/usr/bin/env python3
"""
Multi-Writer Cross-Platform Graphical Setup Wizard (GUI Installer).
Guides the user through destination selection, disk-space verification,
package installation (both `multi_writer` and `multiwriter`), and safe shortcut creation.
"""

import base64
import os
import platform
import shutil
import subprocess
import sys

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
except ImportError:
    HAS_PYQT = False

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

    class QWizardPage:
        def __init__(self, *args, **kwargs):
            pass

        def setTitle(self, *a):
            pass

        def setSubTitle(self, *a):
            pass

        def registerField(self, *a):
            pass

        def initializePage(self):
            pass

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

        def addPage(self, *a):
            pass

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
            pass

        def setRange(self, *a):
            pass

        def setValue(self, *a):
            pass

    class QMessageBox:
        @staticmethod
        def critical(*a):
            pass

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
    "LICENSE",
    "icon.png",
    "icon.ico",
    "icon.icns",
    "README.md",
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


def _create_windows_lnk(lnk_path: str, target_dir: str) -> None:
    """Create a Windows .lnk shortcut using PowerShell -EncodedCommand with env-var parameter passing."""
    run_py = os.path.join(target_dir, "run.py")
    icon_ico = os.path.join(target_dir, "icon.ico")
    pythonw = shutil.which("pythonw.exe") or "pythonw.exe"
    encoded_cmd = _encode_powershell_command(_PS_CREATE_SHORTCUT_SCRIPT)

    env = os.environ.copy()
    env.update(
        {
            "MW_LNK_PATH": lnk_path,
            "MW_TARGET_PATH": pythonw,
            "MW_ARGUMENTS": f'"{run_py}"',
            "MW_WORKDIR": target_dir,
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


def _write_linux_desktop_entry(target_file: str, target_dir: str) -> None:
    """Write a freedesktop .desktop launcher pointing cleanly to target_dir/run.py."""
    icon_path = os.path.join(target_dir, "icon.png")
    run_py = os.path.join(target_dir, "run.py").replace("\\", "\\\\").replace('"', '\\"')
    entry = (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=Multi-Writer\n"
        "Comment=Offline Writing Studio\n"
        f'Exec=python3 "{run_py}" %F\n'
        f"Icon={icon_path}\n"
        "Terminal=false\n"
        "Categories=Office;WordProcessor;\n"
    )
    with open(target_file, "w", encoding="utf-8") as f:
        f.write(entry)
    os.chmod(target_file, 0o755)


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
            launcher = os.path.join(desktop_dir, "Multi-Writer.command")
            with open(launcher, "w", encoding="utf-8") as f:
                f.write("#!/usr/bin/env bash\n")
                f.write(f'exec python3 "{os.path.join(target_dir, "run.py")}" "$@"\n')
            os.chmod(launcher, 0o755)


def create_menu_shortcut(target_dir: str) -> None:
    """Create an Applications / Start Menu shortcut on Linux or Windows."""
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


def perform_installation(
    src_dir: str,
    target_dir: str,
    create_desktop: bool,
    create_menu: bool,
    progress_callback=None,
) -> None:
    """Execute verified non-overlapping file copying and shortcut registration."""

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

    notify(50, "Copying packaging metadata and launcher files...")
    for fname in INSTALL_FILES:
        src_file = os.path.join(src_dir, fname)
        dst_file = os.path.join(target_dir, fname)
        if os.path.isfile(src_file):
            shutil.copy2(src_file, dst_file)

    notify(65, "Configuring bundled executable (if present)...")
    dist_bin = os.path.join(src_dir, "dist", "Multi-Writer")
    if os.path.isdir(dist_bin):
        dist_dst = os.path.join(target_dir, "bin")
        if os.path.exists(dist_dst):
            shutil.rmtree(dist_dst)
        shutil.copytree(dist_bin, dist_dst)

    notify(85, "Creating shortcuts...")
    if create_desktop:
        create_desktop_shortcut(target_dir)

    if create_menu:
        create_menu_shortcut(target_dir)

    notify(100, "Installation complete!")


class InstallWorker(QThread):
    progress = pyqtSignal(int, str)
    finished = pyqtSignal(bool, str)

    def __init__(self, src_dir: str, target_dir: str, create_desktop: bool, create_menu: bool):
        super().__init__()
        self.src_dir = src_dir
        self.target_dir = target_dir
        self.create_desktop = create_desktop
        self.create_menu = create_menu

    def run(self):
        try:
            perform_installation(
                self.src_dir,
                self.target_dir,
                self.create_desktop,
                self.create_menu,
                lambda pct, msg: self.progress.emit(pct, msg),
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

        title = QLabel("<h2>Install Multi-Writer v1.1.0</h2>")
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
        wizard = self.wizard()
        target = wizard.dir_page.path_in.text()
        desktop = wizard.options_page.cb_desktop.isChecked()
        menu = wizard.options_page.cb_menu.isChecked()

        src_dir = os.path.abspath(os.path.dirname(__file__))

        self.worker = InstallWorker(src_dir, target, desktop, menu)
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


class MultiWriterSetupWizard(QWizard):
    def __init__(self, parent=None):
        super().__init__(parent)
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


def cli_installer() -> int:
    """Text-based interactive setup wizard fallback when GUI is unavailable."""
    print("=" * 60)
    print("Multi-Writer v1.1.0 Setup Wizard")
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
        )
        print("\nMulti-Writer was successfully installed!")
        print(f"Location: {target_dir}")
        print(f'Run command: python3 "{os.path.join(target_dir, "run.py")}"\n')
        return 0
    except Exception as exc:
        print(f"\n[ERROR] Installation failed: {exc}", file=sys.stderr)
        return 1


def main() -> None:
    if "-h" in sys.argv or "--help" in sys.argv:
        print("Multi-Writer Setup Wizard")
        print("Usage:")
        print("  python installer_gui.py        Launch Graphical Setup Wizard (requires PyQt6)")
        print("  python installer_gui.py --cli  Run interactive Command-Line Setup Wizard")
        print("  python installer_gui.py --help Show this help message")
        return

    if "--cli" in sys.argv or not HAS_PYQT:
        if not HAS_PYQT:
            print("[INFO] PyQt6 GUI environment not detected.")
            print("[INFO] Starting interactive Command-Line Setup Wizard...\n")
        sys.exit(cli_installer())

    app = QApplication(sys.argv)
    wizard = MultiWriterSetupWizard()
    wizard.show()
    res = wizard.exec()

    if res == QWizard.DialogCode.Accepted and wizard.finish_page.cb_launch.isChecked():
        target_dir = wizard.dir_page.path_in.text()
        run_file = os.path.join(target_dir, "run.py")
        if os.path.exists(run_file):
            subprocess.Popen([sys.executable, run_file])


if __name__ == "__main__":
    main()
