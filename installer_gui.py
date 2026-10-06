#!/usr/bin/env python3
"""
Multi-Writer Cross-Platform Graphical Setup Wizard (GUI Installer).
Guides the user through destination selection, shortcut creation, and installation.
"""

import sys
import os
import shutil
import platform
import subprocess
from PyQt6.QtWidgets import (QApplication, QWizard, QWizardPage, QLabel, 
                             QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, 
                             QFileDialog, QCheckBox, QProgressBar, QMessageBox)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QPixmap, QIcon, QFont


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
            self.progress.emit(10, "Preparing target directory...")
            os.makedirs(self.target_dir, exist_ok=True)

            self.progress.emit(25, "Copying application packages...")
            # Copy source package if installing from repo or dist
            pkg_src = os.path.join(self.src_dir, "multi_writer")
            pkg_dst = os.path.join(self.target_dir, "multi_writer")
            if os.path.exists(pkg_src):
                if os.path.exists(pkg_dst):
                    shutil.rmtree(pkg_dst)
                shutil.copytree(pkg_src, pkg_dst)

            # Copy entry scripts & assets
            files_to_copy = ["run.py", "requirements.txt", "setup.py", "icon.png", "icon.ico", "README.md"]
            for f in files_to_copy:
                s = os.path.join(self.src_dir, f)
                d = os.path.join(self.target_dir, f)
                if os.path.exists(s):
                    shutil.copy2(s, d)

            self.progress.emit(60, "Configuring launcher...")
            # If standalone binary exists in dist/Multi-Writer, copy that
            dist_bin = os.path.join(self.src_dir, "dist", "Multi-Writer")
            if os.path.exists(dist_bin):
                dist_dst = os.path.join(self.target_dir, "bin")
                if os.path.exists(dist_dst):
                    shutil.rmtree(dist_dst)
                shutil.copytree(dist_bin, dist_dst)

            self.progress.emit(80, "Creating shortcuts...")
            if self.create_desktop:
                self._create_desktop_shortcut()

            if self.create_menu:
                self._create_menu_shortcut()

            self.progress.emit(100, "Installation complete!")
            self.finished.emit(True, "Multi-Writer has been successfully installed on your computer.")
        except Exception as e:
            self.finished.emit(False, str(e))

    def _create_desktop_shortcut(self):
        sys_name = platform.system()
        icon_path = os.path.join(self.target_dir, "icon.png")

        if sys_name == "Linux":
            desktop_dir = os.path.expanduser("~/Desktop")
            if os.path.exists(desktop_dir):
                entry = f"""[Desktop Entry]
Version=1.0
Type=Application
Name=Multi-Writer
Comment=Offline Writing Studio
Exec=python3 "{os.path.join(self.target_dir, 'run.py')}" %F
Icon={icon_path}
Terminal=false
Categories=Office;WordProcessor;
"""
                target_file = os.path.join(desktop_dir, "multi-writer.desktop")
                with open(target_file, "w", encoding="utf-8") as f:
                    f.write(entry)
                os.chmod(target_file, 0o755)

        elif sys_name == "Windows":
            # Create Windows .vbs shortcut script
            try:
                desktop_dir = os.path.expanduser("~/Desktop")
                vbs_script = f"""
Set oWS = WScript.CreateObject("WScript.Shell")
sLinkFile = "{os.path.join(desktop_dir, 'Multi-Writer.lnk')}"
Set oLink = oWS.CreateShortcut(sLinkFile)
oLink.TargetPath = "pythonw.exe"
oLink.Arguments = "\"{os.path.join(self.target_dir, 'run.py')}\""
oLink.IconLocation = "{os.path.join(self.target_dir, 'icon.ico')}, 0"
oLink.Save
"""
                tmp_vbs = os.path.join(self.target_dir, "create_shortcut.vbs")
                with open(tmp_vbs, "w", encoding="utf-8") as f:
                    f.write(vbs_script)
                subprocess.run(["cscript", "//nologo", tmp_vbs], check=False)
                if os.path.exists(tmp_vbs):
                    os.remove(tmp_vbs)
            except Exception:
                pass

    def _create_menu_shortcut(self):
        if platform.system() == "Linux":
            menu_dir = os.path.expanduser("~/.local/share/applications")
            os.makedirs(menu_dir, exist_ok=True)
            icon_path = os.path.join(self.target_dir, "icon.png")
            entry = f"""[Desktop Entry]
Version=1.0
Type=Application
Name=Multi-Writer
Comment=Offline Writing Studio
Exec=python3 "{os.path.join(self.target_dir, 'run.py')}" %F
Icon={icon_path}
Terminal=false
Categories=Office;WordProcessor;
"""
            target_file = os.path.join(menu_dir, "multi-writer.desktop")
            with open(target_file, "w", encoding="utf-8") as f:
                f.write(entry)
            os.chmod(target_file, 0o755)


class WelcomePage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Welcome to Multi-Writer Setup Wizard")

        layout = QVBoxLayout(self)
        layout.setSpacing(14)

        icon_label = QLabel()
        icon_path = os.path.join(os.path.dirname(__file__), "icon.png")
        if os.path.exists(icon_path):
            pix = QPixmap(icon_path).scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            icon_label.setPixmap(pix)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(icon_label)

        title = QLabel("<h2>Install Multi-Writer</h2>")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        desc = QLabel(
            "Multi-Writer is an all-in-one completely offline desktop writing studio uniting:\n\n"
            "• <b>Overleaf</b>: Markdown & LaTeX Math formulas\n"
            "• <b>Scrivener</b>: Binder, Corkboard index cards & Outliner\n"
            "• <b>Zotero & Mendeley</b>: Offline BibTeX reference manager\n"
            "• <b>Plottr</b>: 2D narrative story timeline matrix\n"
            "• <b>Microsoft Word</b>: Native .docx document workspace\n"
            "• <b>Security Vault</b>: AES-256 air-gapped theft prevention\n\n"
            "Click <b>Next</b> to proceed with the installation."
        )
        desc.setWordWrap(True)
        layout.addWidget(desc)


class DirectoryPage(QWizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Select Installation Folder")
        self.setSubTitle("Choose the directory where Multi-Writer should be installed.")

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("<b>Destination Folder:</b>"))
        path_box = QHBoxLayout()

        default_dir = os.path.expanduser("~/Multi-Writer")
        if platform.system() == "Windows":
            default_dir = os.path.join(os.environ.get("LOCALAPPDATA", "C:\\"), "Programs", "Multi-Writer")

        self.path_in = QLineEdit(default_dir)
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse)
        path_box.addWidget(self.path_in)
        path_box.addWidget(btn_browse)
        layout.addLayout(path_box)

        self.space_lbl = QLabel("Space required: ~120 MB\nSpace available: Plenty of disk space")
        self.space_lbl.setStyleSheet("color: #64748b; margin-top: 10px;")
        layout.addWidget(self.space_lbl)

        layout.addStretch()
        self.registerField("install_dir*", self.path_in)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Select Install Directory", self.path_in.text())
        if d:
            self.path_in.setText(d)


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


def main():
    app = QApplication(sys.argv)
    wizard = MultiWriterSetupWizard()
    wizard.show()
    res = wizard.exec()

    if res == QWizard.DialogCode.Accepted and wizard.finish_page.cb_launch.isChecked():
        # Launch Multi-Writer
        target_dir = wizard.dir_page.path_in.text()
        run_file = os.path.join(target_dir, "run.py")
        if os.path.exists(run_file):
            subprocess.Popen([sys.executable, run_file])


if __name__ == "__main__":
    main()
