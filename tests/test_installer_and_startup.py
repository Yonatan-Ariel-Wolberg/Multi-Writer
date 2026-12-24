"""
Comprehensive unit and static validation tests for Multi-Writer installers,
clean uninstallers, Windows Program Files startup safety, PyInstaller WebEngine
bundling, Inno Setup configuration, and cross-file mirror parity.
"""

import base64
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

try:
    import yaml
except ImportError:
    yaml = None

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import installer_gui
from multi_writer.core import project as project_mod
from multi_writer.ui import main_window as main_window_mod
from tests.qt_test_helpers import process_qt_events


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class _DummyWidget:
    """Minimal no-op widget double for headless MultiWriterApp startup tests."""

    def __init__(self):
        self.manager = None

    def _refresh_table(self):
        pass

    def set_references(self, *args, **kwargs):
        pass

    def set_project(self, *args, **kwargs):
        pass

    def load_project(self, *args, **kwargs):
        pass

    def set_text(self, *args, **kwargs):
        pass

    def get_text(self):
        return ""

    def setCurrentWidget(self, *args, **kwargs):
        pass

    def load_item(self, *args, **kwargs):
        pass

    def analyze_text(self, *args, **kwargs):
        pass

    def setText(self, *args, **kwargs):
        pass

    def stop(self):
        pass

    def update_progress(self, *args, **kwargs):
        pass


_QT_APP = None


def _ensure_qt_app_if_available():
    """Initialize and retain a singleton offscreen QApplication only if PyQt6 is installed."""
    global _QT_APP
    if main_window_mod.PYQT_AVAILABLE:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        qapp = main_window_mod.QApplication.instance()
        if qapp is None:
            qapp = main_window_mod.QApplication([])
        _QT_APP = qapp
        return qapp
    return None


class TestWritableProjectDirAndStartup(unittest.TestCase):
    def test_is_program_files_path_detection(self):
        self.assertTrue(project_mod._is_program_files_path(r"C:\Program Files\Multi-Writer"))
        self.assertTrue(project_mod._is_program_files_path(r"c:\program files (x86)\Multi-Writer\My_Manuscript"))
        self.assertTrue(project_mod._is_program_files_path("/tmp/sandbox/Program Files/Multi-Writer"))
        self.assertFalse(project_mod._is_program_files_path("/tmp/user/Documents/Multi-Writer Projects"))

    def test_get_default_user_projects_dir_write_probe_fallback(self):
        """Read-only Documents must fail the create+unlink probe and fall back to a writable dir."""
        with tempfile.TemporaryDirectory() as tmp_root:
            fake_home = os.path.join(tmp_root, "home")
            fake_docs = os.path.join(fake_home, "Documents", "Multi-Writer Projects")
            fake_localappdata = os.path.join(tmp_root, "LocalAppData")
            os.makedirs(fake_docs, exist_ok=True)
            os.makedirs(fake_localappdata, exist_ok=True)

            # Reject all Documents/Home candidates (including real runner Documents from
            # QStandardPaths / SHGetFolderPathW on Windows/macOS/Linux) so ONLY paths
            # strictly under fake_localappdata pass the write probe.
            real_probe = project_mod._probe_writable_dir
            localappdata_root = os.path.normcase(os.path.abspath(fake_localappdata))

            def selective_probe(candidate: str):
                abs_cand = os.path.normcase(os.path.abspath(candidate))
                if abs_cand == localappdata_root or abs_cand.startswith(localappdata_root + os.sep):
                    return real_probe(candidate)
                return None

            with mock.patch.object(project_mod.Path, "home", return_value=Path(fake_home)), \
                 mock.patch.object(project_mod, "_probe_writable_dir", side_effect=selective_probe), \
                 mock.patch.object(project_mod.sys, "platform", "win32"), \
                 mock.patch.dict(os.environ, {"LOCALAPPDATA": fake_localappdata}, clear=False):
                resolved = project_mod.get_default_user_projects_dir()

            expected_local = os.path.abspath(os.path.join(fake_localappdata, "Multi-Writer", "Projects"))
            self.assertEqual(resolved, expected_local)
            self.assertTrue(os.path.isdir(resolved))
            self.assertFalse(project_mod._is_program_files_path(resolved))

    def test_probe_writable_dir_rejects_readonly_directory_and_program_files(self):
        """_probe_writable_dir rejects Program Files and real read-only directories."""
        with tempfile.TemporaryDirectory() as tmp_root:
            pf_dir = os.path.join(tmp_root, "Program Files", "Multi-Writer")
            os.makedirs(pf_dir, exist_ok=True)
            self.assertIsNone(project_mod._probe_writable_dir(pf_dir))

            writable_dir = os.path.join(tmp_root, "writable_projects")
            verified = project_mod._probe_writable_dir(writable_dir)
            self.assertEqual(verified, os.path.abspath(writable_dir))
            # Probe file must be cleaned up immediately after verification
            self.assertEqual(os.listdir(writable_dir), [])

            if os.name == "posix" and os.geteuid() != 0:
                ro_dir = os.path.join(tmp_root, "readonly_docs")
                os.makedirs(ro_dir, exist_ok=True)
                os.chmod(ro_dir, 0o555)
                try:
                    self.assertIsNone(project_mod._probe_writable_dir(ro_dir))
                finally:
                    os.chmod(ro_dir, 0o755)

    def _create_headless_app(self, project_path=None):
        _ensure_qt_app_if_available()

        def fake_init_ui(app_self):
            app_self.ref_tab = _DummyWidget()
            app_self.editor_tab = _DummyWidget()
            app_self.latex_editor_tab = _DummyWidget()
            app_self.plottr_tab = _DummyWidget()
            app_self.chars_tab = _DummyWidget()
            app_self.binder = _DummyWidget()
            app_self.data_studio_tab = _DummyWidget()
            app_self.asset_shelf = _DummyWidget()
            app_self.inspector = _DummyWidget()
            app_self.context_dock = _DummyWidget()
            app_self.tabs = _DummyWidget()
            app_self.save_debounce_timer = _DummyWidget()

        with mock.patch.object(main_window_mod.MultiWriterApp, "_init_ui", fake_init_ui), \
             mock.patch.object(main_window_mod.MultiWriterApp, "_create_menus", lambda s: None), \
             mock.patch.object(main_window_mod.MultiWriterApp, "apply_theme", lambda s, dark=True: None), \
             mock.patch.object(main_window_mod.QMessageBox, "critical", lambda *a, **k: None), \
             mock.patch.object(main_window_mod.QMessageBox, "warning", lambda *a, **k: None), \
             mock.patch.object(main_window_mod.QMessageBox, "information", lambda *a, **k: None), \
             mock.patch.object(main_window_mod.QMessageBox, "question", lambda *a, **k: None):
            return main_window_mod.MultiWriterApp(project_path=project_path)

    def test_main_window_startup_permission_error_fallback_and_no_infinite_recursion(self):
        """Startup falls back cleanly on PermissionError and tracks project_loaded accurately."""
        with tempfile.TemporaryDirectory() as tmp_root:
            safe_projects_root = os.path.join(tmp_root, "SafeProjects")
            forbidden_dir = os.path.join(tmp_root, "ForbiddenTarget")
            os.makedirs(safe_projects_root, exist_ok=True)
            os.makedirs(forbidden_dir, exist_ok=True)

            orig_init_new = main_window_mod.MultiWriterProject.initialize_new

            def fail_on_forbidden(proj_self, *args, **kwargs):
                if os.path.abspath(proj_self.root_dir) == os.path.abspath(forbidden_dir):
                    raise PermissionError("Access denied in simulated Program Files")
                return orig_init_new(proj_self, *args, **kwargs)

            with mock.patch.object(main_window_mod, "get_default_user_projects_dir", return_value=safe_projects_root), \
                 mock.patch.object(project_mod, "get_default_user_projects_dir", return_value=safe_projects_root), \
                 mock.patch.object(main_window_mod.MultiWriterProject, "initialize_new", fail_on_forbidden):
                app = self._create_headless_app(project_path=forbidden_dir)

            expected_safe = os.path.abspath(os.path.join(safe_projects_root, "My_Manuscript"))
            self.assertTrue(app.project_loaded)
            self.assertIsNotNone(app.project)
            self.assertEqual(os.path.abspath(app.project.root_dir), expected_safe)
            if app.project is not None and hasattr(app.project, "release_lock"):
                app.project.release_lock()
            if main_window_mod.PYQT_AVAILABLE and hasattr(app, "deleteLater"):
                app.deleteLater()
                process_qt_events()
            self.assertTrue(os.path.exists(os.path.join(expected_safe, "project.json")))

            # Program Files path passed to create_new_project must redirect safely (case-insensitive)
            with mock.patch.object(main_window_mod, "get_default_user_projects_dir", return_value=safe_projects_root), \
                 mock.patch.object(main_window_mod.QMessageBox, "critical", lambda *a, **k: None), \
                 mock.patch.object(main_window_mod.QMessageBox, "warning", lambda *a, **k: None), \
                 mock.patch.object(main_window_mod.QMessageBox, "information", lambda *a, **k: None), \
                 mock.patch.object(main_window_mod.QMessageBox, "question", lambda *a, **k: None):
                ok = app.create_new_project(r"c:\program files\Multi-Writer\BadTarget")
            self.assertTrue(ok)
            self.assertEqual(os.path.abspath(app.project.root_dir), expected_safe)

            # Unnormalized path equal to safe_dir must NOT recurse infinitely when initialize_new fails
            unnormalized_safe = os.path.join(safe_projects_root, "sub", "..", "My_Manuscript")
            app.project = None
            with mock.patch.object(main_window_mod, "get_default_user_projects_dir", return_value=safe_projects_root), \
                 mock.patch.object(main_window_mod.MultiWriterProject, "initialize_new", side_effect=PermissionError("disk locked")), \
                 mock.patch.object(main_window_mod.QMessageBox, "critical", lambda *a, **k: None), \
                 mock.patch.object(main_window_mod.QMessageBox, "warning", lambda *a, **k: None), \
                 mock.patch.object(main_window_mod.QMessageBox, "information", lambda *a, **k: None), \
                 mock.patch.object(main_window_mod.QMessageBox, "question", lambda *a, **k: None):
                result = app.create_new_project(unnormalized_safe)
            self.assertFalse(result)
            self.assertIsNone(app.project)
            if main_window_mod.PYQT_AVAILABLE and hasattr(app, "deleteLater"):
                app.deleteLater()
                process_qt_events()

    def test_main_window_startup_failed_open_project_triggers_fallback(self):
        """If open_project(project_path) returns False on PermissionError, startup falls back."""
        with tempfile.TemporaryDirectory() as tmp_root:
            safe_projects_root = os.path.join(tmp_root, "SafeProjects")
            broken_dir = os.path.join(tmp_root, "BrokenProject")
            os.makedirs(safe_projects_root, exist_ok=True)
            os.makedirs(broken_dir, exist_ok=True)
            with open(os.path.join(broken_dir, "project.json"), "w", encoding="utf-8") as fh:
                fh.write("{}")

            orig_load = main_window_mod.MultiWriterProject.load

            def fail_on_broken(proj_self, *args, **kwargs):
                if os.path.abspath(proj_self.root_dir) == os.path.abspath(broken_dir):
                    raise PermissionError("Unreadable project.json")
                return orig_load(proj_self, *args, **kwargs)

            with mock.patch.object(main_window_mod, "get_default_user_projects_dir", return_value=safe_projects_root), \
                 mock.patch.object(project_mod, "get_default_user_projects_dir", return_value=safe_projects_root), \
                 mock.patch.object(main_window_mod.MultiWriterProject, "load", fail_on_broken):
                app = self._create_headless_app(project_path=broken_dir)

            expected_safe = os.path.abspath(os.path.join(safe_projects_root, "My_Manuscript"))
            self.assertTrue(app.project_loaded)
            self.assertIsNotNone(app.project)
            self.assertEqual(os.path.abspath(app.project.root_dir), expected_safe)
            if app.project is not None and hasattr(app.project, "release_lock"):
                app.project.release_lock()
            if main_window_mod.PYQT_AVAILABLE and hasattr(app, "deleteLater"):
                app.deleteLater()
                process_qt_events()


class TestInstallerGuiAndCleanUninstall(unittest.TestCase):
    def _create_mock_source_tree(self, src_dir: str) -> None:
        os.makedirs(os.path.join(src_dir, "multi_writer"), exist_ok=True)
        os.makedirs(os.path.join(src_dir, "multiwriter"), exist_ok=True)
        with open(os.path.join(src_dir, "multi_writer", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write("")
        with open(os.path.join(src_dir, "multiwriter", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write("")
        for fname in ("run.py", "pyproject.toml", "requirements.txt", "LICENSE", "icon.png", "icon.ico", "icon.icns", "uninstall.sh", "uninstall.ps1"):
            with open(os.path.join(src_dir, fname), "w", encoding="utf-8") as fh:
                fh.write("# mock file\n")

    def test_perform_installation_non_overlapping_and_no_venv(self):
        with tempfile.TemporaryDirectory() as tmp_root:
            src_dir = os.path.join(tmp_root, "source_repo")
            dst_dir = os.path.join(tmp_root, "installed_app")
            self._create_mock_source_tree(src_dir)

            # Reject identical and nested target paths
            with self.assertRaises(ValueError):
                installer_gui.perform_installation(src_dir, src_dir, False, False, setup_venv=False)
            with self.assertRaises(ValueError):
                installer_gui.perform_installation(src_dir, os.path.join(src_dir, "sub"), False, False, setup_venv=False)

            progress_events = []
            installer_gui.perform_installation(
                src_dir,
                dst_dir,
                create_desktop=False,
                create_menu=False,
                progress_callback=lambda pct, msg: progress_events.append((pct, msg)),
                setup_venv=False,
            )

            self.assertTrue(os.path.isfile(os.path.join(dst_dir, "run.py")))
            self.assertTrue(os.path.isdir(os.path.join(dst_dir, "multi_writer")))
            self.assertTrue(os.path.isdir(os.path.join(dst_dir, "multiwriter")))
            self.assertTrue(os.path.isfile(os.path.join(dst_dir, "uninstall.sh")))
            self.assertTrue(os.path.isfile(os.path.join(dst_dir, "uninstall.ps1")))
            self.assertFalse(os.path.exists(os.path.join(dst_dir, ".venv")))
            self.assertEqual(progress_events[-1][0], 100)

    def test_resolve_launch_command_priority_windows_and_unix(self):
        with tempfile.TemporaryDirectory() as tmp_root:
            run_py = os.path.join(tmp_root, "run.py")
            with open(run_py, "w", encoding="utf-8") as fh:
                fh.write("print('ok')\n")

            # 1. Fallback to sys.executable when neither bundled binary nor .venv exists
            self.assertEqual(
                installer_gui.resolve_launch_command(tmp_root, system_name="Windows"),
                [sys.executable, os.path.abspath(run_py)],
            )
            self.assertEqual(
                installer_gui.resolve_launch_command(tmp_root, system_name="Linux"),
                [sys.executable, os.path.abspath(run_py)],
            )

            # 2. Prefer .venv interpreter over sys.executable
            win_pythonw = os.path.join(tmp_root, ".venv", "Scripts", "pythonw.exe")
            unix_python = os.path.join(tmp_root, ".venv", "bin", "python")
            os.makedirs(os.path.dirname(win_pythonw), exist_ok=True)
            os.makedirs(os.path.dirname(unix_python), exist_ok=True)
            with open(win_pythonw, "w", encoding="utf-8") as fh:
                fh.write("")
            with open(unix_python, "w", encoding="utf-8") as fh:
                fh.write("")

            self.assertEqual(
                installer_gui.resolve_launch_command(tmp_root, system_name="Windows"),
                [os.path.abspath(win_pythonw), os.path.abspath(run_py)],
            )
            self.assertEqual(
                installer_gui.resolve_launch_command(tmp_root, system_name="Linux"),
                [os.path.abspath(unix_python), os.path.abspath(run_py)],
            )

            # 3. Prefer bundled binary over .venv
            win_bundled = os.path.join(tmp_root, "bin", "Multi-Writer.exe")
            unix_bundled = os.path.join(tmp_root, "bin", "Multi-Writer")
            os.makedirs(os.path.dirname(win_bundled), exist_ok=True)
            with open(win_bundled, "w", encoding="utf-8") as fh:
                fh.write("")
            with open(unix_bundled, "w", encoding="utf-8") as fh:
                fh.write("")

            self.assertEqual(
                installer_gui.resolve_launch_command(tmp_root, system_name="Windows"),
                [os.path.abspath(win_bundled)],
            )
            self.assertEqual(
                installer_gui.resolve_launch_command(tmp_root, system_name="Linux"),
                [os.path.abspath(unix_bundled)],
            )

    def test_directory_page_validate_progress_reset_and_finish_launch(self):
        _ensure_qt_app_if_available()
        with tempfile.TemporaryDirectory() as tmp_root:
            src_dir = os.path.join(tmp_root, "src")
            dst_dir = os.path.join(tmp_root, "dst")
            os.makedirs(src_dir, exist_ok=True)
            os.makedirs(dst_dir, exist_ok=True)
            with open(os.path.join(dst_dir, "run.py"), "w", encoding="utf-8") as fh:
                fh.write("# launcher\n")

            wizard = installer_gui.MultiWriterSetupWizard(setup_venv=False)
            wizard.dir_page._src_dir = src_dir

            # Overlapping target must be rejected before InstallProgressPage
            wizard.dir_page.path_in.setText(src_dir)
            with mock.patch.object(installer_gui.QMessageBox, "warning") as warn_mock:
                self.assertFalse(wizard.dir_page.validatePage())
                warn_mock.assert_called_once()

            # Insufficient disk space must be rejected
            wizard.dir_page.path_in.setText(dst_dir)
            with mock.patch.object(installer_gui, "get_free_disk_space_bytes", return_value=128), \
                 mock.patch.object(installer_gui.QMessageBox, "warning") as warn_mock:
                self.assertFalse(wizard.dir_page.validatePage())
                warn_mock.assert_called_once()

            # Valid non-overlapping target with space succeeds
            self.assertTrue(wizard.dir_page.validatePage())

            # InstallProgressPage.initializePage resets is_done and progress_bar for Back -> Next retry
            wizard.progress_page.is_done = True
            wizard.progress_page.progress_bar.setValue(85)
            with mock.patch.object(installer_gui.InstallWorker, "start", lambda s: None):
                wizard.progress_page.initializePage()
            self.assertFalse(wizard.progress_page.is_done)
            self.assertEqual(wizard.progress_page.progress_bar.value(), 0)

            # FinishPage launches using resolve_launch_command and cwd=get_default_user_projects_dir()
            safe_cwd = os.path.join(tmp_root, "Documents", "Multi-Writer Projects")
            os.makedirs(safe_cwd, exist_ok=True)
            with mock.patch.object(installer_gui, "get_default_user_projects_dir", return_value=safe_cwd), \
                 mock.patch.object(installer_gui.subprocess, "Popen") as popen_mock:
                wizard.finish_page.launch_installed_app(dst_dir)
            expected_cmd = installer_gui.resolve_launch_command(dst_dir)
            popen_mock.assert_called_once_with(expected_cmd, cwd=safe_cwd)

    def test_windows_lnk_encoded_command_handles_quotes_spaces_and_dollar(self):
        with tempfile.TemporaryDirectory() as tmp_root:
            tricky_dir = os.path.join(tmp_root, "O'Brien's $Dir", "Multi Writer")
            os.makedirs(os.path.join(tricky_dir, ".venv", "Scripts"), exist_ok=True)
            venv_pythonw = os.path.join(tricky_dir, ".venv", "Scripts", "pythonw.exe")
            run_py = os.path.join(tricky_dir, "run.py")
            with open(venv_pythonw, "w", encoding="utf-8") as fh:
                fh.write("")
            with open(run_py, "w", encoding="utf-8") as fh:
                fh.write("")

            lnk_path = os.path.join(tmp_root, "O'Brien Desktop", "Multi-Writer.lnk")
            safe_docs = os.path.join(tmp_root, "User Docs", "Multi-Writer Projects")
            os.makedirs(safe_docs, exist_ok=True)

            captured = {}

            def fake_run(cmd, env=None, **kwargs):
                captured["cmd"] = cmd
                captured["env"] = env
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch.object(installer_gui, "get_default_user_projects_dir", return_value=safe_docs), \
                 mock.patch.object(installer_gui.subprocess, "run", side_effect=fake_run):
                installer_gui._create_windows_lnk(lnk_path, tricky_dir)

            cmd = captured["cmd"]
            self.assertIn("-EncodedCommand", cmd)
            enc_idx = cmd.index("-EncodedCommand") + 1
            decoded_script = base64.b64decode(cmd[enc_idx]).decode("utf-16-le")
            self.assertEqual(decoded_script, installer_gui._PS_CREATE_SHORTCUT_SCRIPT)
            # No raw path interpolation inside PowerShell code (strictly env-var driven)
            self.assertNotIn("O'Brien", decoded_script)
            self.assertEqual(captured["env"]["MW_LNK_PATH"], lnk_path)
            self.assertEqual(captured["env"]["MW_TARGET_PATH"], os.path.abspath(venv_pythonw))
            self.assertEqual(captured["env"]["MW_ARGUMENTS"], f'"{os.path.abspath(run_py)}"')
            self.assertEqual(captured["env"]["MW_WORKDIR"], safe_docs)

    def test_macos_create_menu_shortcut_creates_applications_bundle(self):
        with tempfile.TemporaryDirectory() as tmp_root:
            fake_home = os.path.join(tmp_root, "home")
            target_dir = os.path.join(tmp_root, "install_target")
            os.makedirs(fake_home, exist_ok=True)
            os.makedirs(os.path.join(target_dir, ".venv", "bin"), exist_ok=True)
            venv_py = os.path.join(target_dir, ".venv", "bin", "python")
            with open(venv_py, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\n")
            with open(os.path.join(target_dir, "run.py"), "w", encoding="utf-8") as fh:
                fh.write("")
            with open(os.path.join(target_dir, "icon.icns"), "wb") as fh:
                fh.write(b"icns")

            with mock.patch.object(installer_gui.platform, "system", return_value="Darwin"), \
                 mock.patch.dict(os.environ, {"HOME": fake_home, "USERPROFILE": fake_home}, clear=False):
                installer_gui.create_menu_shortcut(target_dir)

            app_bundle = os.path.join(fake_home, "Applications", "Multi-Writer.app")
            plist = os.path.join(app_bundle, "Contents", "Info.plist")
            launcher = os.path.join(app_bundle, "Contents", "MacOS", "Multi-Writer")
            self.assertTrue(os.path.isfile(plist))
            self.assertTrue(os.path.isfile(launcher))
            if os.name == "posix":
                self.assertTrue(os.stat(launcher).st_mode & stat.S_IXUSR)
            with open(launcher, "r", encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn(os.path.abspath(venv_py), content)
            self.assertIn(os.path.abspath(os.path.join(target_dir, "run.py")), content)

    def test_perform_clean_uninstall_preserves_and_purges_manuscripts(self):
        """perform_clean_uninstall removes app/shortcuts/caches while preserving manuscripts by default."""
        with tempfile.TemporaryDirectory() as tmp_root:
            fake_home = os.path.join(tmp_root, "home")
            fake_appdata = os.path.join(tmp_root, "AppData", "Roaming")
            fake_localappdata = os.path.join(tmp_root, "AppData", "Local")
            install_dir = os.path.join(fake_localappdata, "Multi-Writer")

            # Populate app files + embedded Projects + external Documents manuscripts
            os.makedirs(os.path.join(install_dir, "multi_writer"), exist_ok=True)
            with open(os.path.join(install_dir, "run.py"), "w", encoding="utf-8") as fh:
                fh.write("print('mw')\n")

            local_proj_file = os.path.join(install_dir, "Projects", "LocalDraft", "project.json")
            os.makedirs(os.path.dirname(local_proj_file), exist_ok=True)
            with open(local_proj_file, "w", encoding="utf-8") as fh:
                fh.write('{"title": "Local Draft"}')

            docs_proj_file = os.path.join(fake_home, "Documents", "Multi-Writer Projects", "Thesis", "project.json")
            os.makedirs(os.path.dirname(docs_proj_file), exist_ok=True)
            with open(docs_proj_file, "w", encoding="utf-8") as fh:
                fh.write('{"title": "Doctoral Thesis"}')

            # Populate shortcuts, wrappers, icons, caches, and offline AI model caches across platforms
            removable_files = [
                os.path.join(fake_home, ".local", "share", "applications", "multi-writer.desktop"),
                os.path.join(fake_home, "Desktop", "multi-writer.desktop"),
                os.path.join(fake_home, "Desktop", "Multi-Writer.lnk"),
                os.path.join(fake_home, ".local", "bin", "multi-writer"),
                os.path.join(fake_home, ".local", "bin", "uninstall-multi-writer"),
                os.path.join(fake_home, ".local", "share", "icons", "hicolor", "256x256", "apps", "multi-writer.png"),
                os.path.join(fake_home, ".local", "share", "multi-writer", "ollama_models", "blobs", "sha256-test"),
                os.path.join(fake_home, ".local", "share", "multi-writer", "ollama_bundle", "bin", "ollama"),
                os.path.join(fake_home, "Applications", "Multi-Writer.app", "Contents", "Info.plist"),
                os.path.join(fake_home, "Library", "Application Support", "Multi-Writer", "ollama_models", "blobs", "sha256-mac"),
                os.path.join(fake_home, ".config", "MultiWriterStudio", "Multi-Writer.conf"),
                os.path.join(fake_home, ".cache", "MultiWriterStudio", "cache.bin"),
                os.path.join(fake_localappdata, "MultiWriterStudio", "Multi-Writer", "state.json"),
                os.path.join(fake_localappdata, "Multi-Writer", "ollama_models", "blobs", "sha256-win"),
                os.path.join(fake_localappdata, "Multi-Writer", "ollama_bundle", "bin", "ollama.exe"),
                os.path.join(fake_appdata, "MultiWriterStudio", "settings.ini"),
                os.path.join(fake_appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Multi-Writer", "Multi-Writer.lnk"),
            ]
            for fpath in removable_files:
                os.makedirs(os.path.dirname(fpath), exist_ok=True)
                with open(fpath, "w", encoding="utf-8") as fh:
                    fh.write("stub")

            # Pass 1: clean uninstall preserving manuscripts
            report = installer_gui.perform_clean_uninstall(
                install_dir,
                remove_caches=True,
                purge_user_data=False,
                home_dir=fake_home,
                appdata_dir=fake_appdata,
                localappdata_dir=fake_localappdata,
            )
            self.assertEqual(report["errors"], [])
            self.assertFalse(os.path.exists(os.path.join(install_dir, "run.py")))
            self.assertFalse(os.path.exists(os.path.join(install_dir, "multi_writer")))
            for fpath in removable_files:
                self.assertFalse(os.path.exists(fpath), f"Expected removed: {fpath}")
            # Manuscripts MUST still exist!
            self.assertTrue(os.path.isfile(docs_proj_file))
            self.assertTrue(os.path.isfile(local_proj_file))
            self.assertIn(os.path.abspath(os.path.join(fake_home, "Documents", "Multi-Writer Projects")), report["preserved"])

            # Pass 2: explicit purge_user_data=True deletes user manuscripts too
            purge_report = installer_gui.perform_clean_uninstall(
                install_dir,
                remove_caches=True,
                purge_user_data=True,
                home_dir=fake_home,
                appdata_dir=fake_appdata,
                localappdata_dir=fake_localappdata,
            )
            self.assertEqual(purge_report["errors"], [])
            self.assertFalse(os.path.exists(docs_proj_file))
            self.assertFalse(os.path.exists(local_proj_file))
            self.assertFalse(os.path.exists(install_dir))


class TestShellScriptsAndStaticValidation(unittest.TestCase):
    def test_bash_syntax_on_all_shell_scripts(self):
        scripts = [
            "install.sh",
            "docs/install.sh",
            "uninstall.sh",
            "docs/uninstall.sh",
            "install_linux_desktop.sh",
            "build_macos.sh",
            "build_unix.sh",
        ]
        for rel in scripts:
            full_path = os.path.join(REPO_ROOT, rel)
            self.assertTrue(os.path.isfile(full_path), f"Missing script: {rel}")

        if os.name != "posix":
            self.skipTest("POSIX bash required")

        for rel in scripts:
            full_path = os.path.join(REPO_ROOT, rel)
            proc = subprocess.run(["bash", "-n", full_path], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, f"bash -n failed for {rel}: {proc.stderr}")

    def test_uninstall_sh_and_linux_desktop_script_in_isolated_home(self):
        """Safely execute uninstall.sh and install_linux_desktop.sh against a temporary HOME."""
        if os.name != "posix":
            self.skipTest("POSIX bash required")

        uninstall_sh = os.path.join(REPO_ROOT, "uninstall.sh")
        if not sys.platform.startswith("linux"):
            # On macOS runners, verify --help executes cleanly without touching host paths
            help_res = subprocess.run(["bash", uninstall_sh, "--help"], capture_output=True, text=True, check=False)
            self.assertEqual(help_res.returncode, 0, help_res.stderr)
            self.assertIn("--purge-user-data", help_res.stdout)
            return

        with tempfile.TemporaryDirectory() as tmp_home:
            # 1. Test install_linux_desktop.sh install & --uninstall
            env = os.environ.copy()
            env["HOME"] = tmp_home
            install_desktop = os.path.join(REPO_ROOT, "install_linux_desktop.sh")
            res_install = subprocess.run(["bash", install_desktop], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(res_install.returncode, 0, res_install.stderr)
            desktop_file = os.path.join(tmp_home, ".local", "share", "applications", "multi-writer.desktop")
            icon_file = os.path.join(tmp_home, ".local", "share", "icons", "hicolor", "256x256", "apps", "multi-writer.png")
            self.assertTrue(os.path.isfile(desktop_file))
            if os.path.isfile(os.path.join(REPO_ROOT, "icon.png")):
                self.assertTrue(os.path.isfile(icon_file))

            res_unins_desk = subprocess.run(
                ["bash", install_desktop, "--uninstall"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_unins_desk.returncode, 0, res_unins_desk.stderr)
            self.assertFalse(os.path.exists(desktop_file))
            self.assertFalse(os.path.exists(icon_file))

            # 2. Test uninstall.sh preserving manuscripts by default and purging on --purge-user-data --yes
            app_dir = os.path.join(tmp_home, ".local", "share", "multi-writer")
            ollama_models_blob = os.path.join(app_dir, "ollama_models", "blobs", "sha256-gemma3")
            ollama_bundle_bin = os.path.join(app_dir, "ollama_bundle", "bin", "ollama")
            bin_wrapper = os.path.join(tmp_home, ".local", "bin", "multi-writer")
            unins_wrapper = os.path.join(tmp_home, ".local", "bin", "uninstall-multi-writer")
            cache_dir = os.path.join(tmp_home, ".cache", "MultiWriterStudio")
            config_dir = os.path.join(tmp_home, ".config", "MultiWriterStudio")
            manuscript = os.path.join(tmp_home, "Documents", "Multi-Writer Projects", "Book", "project.json")

            for path in (
                os.path.join(app_dir, "run.py"),
                ollama_models_blob,
                ollama_bundle_bin,
                bin_wrapper,
                unins_wrapper,
                desktop_file,
                icon_file,
                os.path.join(cache_dir, "c.dat"),
                os.path.join(config_dir, "s.conf"),
                manuscript,
            ):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("data")

            res_unins = subprocess.run(["bash", uninstall_sh, "--yes"], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(res_unins.returncode, 0, res_unins.stderr)
            self.assertFalse(os.path.exists(app_dir))
            self.assertFalse(os.path.exists(ollama_models_blob))
            self.assertFalse(os.path.exists(ollama_bundle_bin))
            self.assertFalse(os.path.exists(bin_wrapper))
            self.assertFalse(os.path.exists(unins_wrapper))
            self.assertFalse(os.path.exists(desktop_file))
            self.assertFalse(os.path.exists(icon_file))
            self.assertFalse(os.path.exists(cache_dir))
            self.assertFalse(os.path.exists(config_dir))
            self.assertTrue(os.path.isfile(manuscript))

            res_purge = subprocess.run(
                ["bash", uninstall_sh, "--purge-user-data", "--yes"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_purge.returncode, 0, res_purge.stderr)
            self.assertFalse(os.path.exists(manuscript))

    def test_byte_identical_root_and_docs_mirrors(self):
        pairs = [
            ("install.sh", "docs/install.sh"),
            ("install.ps1", "docs/install.ps1"),
            ("uninstall.sh", "docs/uninstall.sh"),
            ("uninstall.ps1", "docs/uninstall.ps1"),
            ("index.html", "docs/index.html"),
        ]
        for root_rel, docs_rel in pairs:
            root_path = os.path.join(REPO_ROOT, root_rel)
            docs_path = os.path.join(REPO_ROOT, docs_rel)
            self.assertTrue(os.path.isfile(root_path), f"Missing {root_rel}")
            self.assertTrue(os.path.isfile(docs_path), f"Missing {docs_rel}")
            self.assertEqual(
                _sha256_file(root_path),
                _sha256_file(docs_path),
                f"SHA-256 mismatch between {root_rel} and {docs_rel}",
            )

    def test_inno_setup_iss_directives_and_clean_uninstall(self):
        iss_path = os.path.join(REPO_ROOT, "installer", "setup.iss")
        with open(iss_path, "r", encoding="utf-8") as fh:
            iss = fh.read()

        self.assertIn("ArchitecturesAllowed=x64compatible", iss)
        self.assertIn("ArchitecturesInstallIn64BitMode=x64compatible", iss)
        self.assertIn("PrivilegesRequired=lowest", iss)
        self.assertIn(r"DefaultDirName={localappdata}\Programs\{#MyAppName}", iss)
        self.assertNotIn("PrivilegesRequiredOverridesAllowed", iss)
        self.assertNotIn("HKLM", iss)
        self.assertNotIn("IsAdminInstallMode", iss)
        self.assertIn(r"UninstallDisplayIcon={app}\icon.ico", iss)
        self.assertIn("UninstallDisplayName={#MyAppName}", iss)
        self.assertIn("CloseApplications=yes", iss)
        self.assertIn("RestartApplications=no", iss)
        self.assertIn('WorkingDir: "{userdocs}"', iss)
        self.assertIn(r'Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"', iss)
        self.assertIn(r'Source: "..\SECURITY.md"; DestDir: "{app}"', iss)
        self.assertIn(r'Source: "..\licenses\*"; DestDir: "{app}\licenses"', iss)
        self.assertIn(r'Source: "..\uninstall.ps1"; DestDir: "{app}"', iss)
        self.assertIn('#define MyAppVersion "1.4.0"', iss)
        self.assertIn("[UninstallDelete]", iss)
        self.assertIn(r'Type: filesandordirs; Name: "{app}"', iss)
        self.assertIn(r'Type: filesandordirs; Name: "{localappdata}\Multi-Writer\ollama_models"', iss)
        self.assertIn(r'Type: filesandordirs; Name: "{localappdata}\Multi-Writer\ollama_bundle"', iss)
        self.assertIn(r'Type: dirifempty; Name: "{localappdata}\Multi-Writer"', iss)
        self.assertIn(r'Type: filesandordirs; Name: "{localappdata}\MultiWriterStudio\Multi-Writer"', iss)
        self.assertIn(r'Type: dirifempty; Name: "{localappdata}\MultiWriterStudio"', iss)
        self.assertIn(r'Type: filesandordirs; Name: "{userappdata}\MultiWriterStudio\Multi-Writer"', iss)
        self.assertIn(r'Type: dirifempty; Name: "{userappdata}\MultiWriterStudio"', iss)
        self.assertIn("[Registry]", iss)
        self.assertIn(r'Root: HKCU; Subkey: "Software\MultiWriterStudio\Multi-Writer"; Flags: uninsdeletekey dontcreatekey', iss)
        self.assertIn(r'Root: HKCU; Subkey: "Software\MultiWriterStudio"; Flags: uninsdeletekeyifempty dontcreatekey', iss)

        # Must remain pure declarative Inno Setup (no fragile Pascal [Code]),
        # desktopicon must be default-checked, and userdocs projects must never be deleted
        self.assertNotIn("[Code]", iss)
        self.assertNotIn("Multi-Writer Projects", iss)
        for line in iss.splitlines():
            if line.strip().startswith('Name: "desktopicon"'):
                self.assertNotIn("unchecked", line)

    def test_build_release_workflow_and_build_scripts_pyinstaller_flags(self):
        wf_path = os.path.join(REPO_ROOT, ".github", "workflows", "build-release.yml")
        with open(wf_path, "r", encoding="utf-8") as fh:
            wf_text = fh.read()

        if yaml is not None:
            parsed = yaml.safe_load(wf_text)
            self.assertIsInstance(parsed, dict)
            self.assertIn("jobs", parsed)
            self.assertIn("build", parsed["jobs"])

        self.assertIn("--clean", wf_text)
        self.assertIn("--hidden-import PySide6.QtWebEngineCore", wf_text)
        self.assertIn("--hidden-import PySide6.QtWebEngineWidgets", wf_text)
        self.assertIn("--hidden-import PySide6.QtWebChannel", wf_text)
        self.assertIn("--exclude-module PyQt6", wf_text)
        self.assertNotIn("--collect-all PySide6", wf_text)
        self.assertNotIn("--collect-all PyQt6", wf_text)
        self.assertNotIn("--exclude-module PySide6.QtQuick", wf_text)
        self.assertNotIn("--exclude-module PySide6.QtQml", wf_text)
        self.assertIn("THIRD_PARTY_NOTICES.md", wf_text)
        self.assertIn("zip -y -r", wf_text)
        self.assertIn("codesign --force --deep --sign -", wf_text)
        self.assertIn("--alert-exceeds-max=yes", wf_text)
        self.assertIn("Frozen Binary Launch Smoke Test", wf_text)
        self.assertIn("fail-fast: false", wf_text)
        self.assertIn("Verify Standalone Binary", wf_text)
        self.assertIn("uninstall.ps1", wf_text)
        self.assertIn("uninstall.sh", wf_text)
        self.assertIn("QT_QPA_PLATFORM: offscreen", wf_text)
        self.assertIn('PYTHONUTF8: "1"', wf_text)
        self.assertIn("libegl1", wf_text)
        self.assertIn("choco install innosetup", wf_text)
        self.assertIn("gh release upload", wf_text)
        self.assertNotIn("actions/upload-artifact", wf_text)
        self.assertIn("v1.4.0", wf_text)
        self.assertNotIn("v1.2.0", wf_text)
        self.assertNotIn("v1.1.3", wf_text)
        self.assertNotIn("v1.1.0", wf_text)
        self.assertIn("scripts/bundle_offline_ollama.py", wf_text)
        self.assertIn("--model smollm2:1.7b", wf_text)
        self.assertIn("--cpu-only-eco", wf_text)
        self.assertIn("-OfflineAI.", wf_text)
        self.assertIn("2_000_000_000", wf_text)
        self.assertIn("SHA256SUMS-${PLATFORM_ID}-offlineai.txt", wf_text)
        self.assertIn("unset GH_TOKEN GITHUB_TOKEN", wf_text)

        for script_rel in ("build_windows.bat", "build_macos.sh", "build_unix.sh"):
            with open(os.path.join(REPO_ROOT, script_rel), "r", encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("--clean", text, script_rel)
            self.assertIn("--hidden-import PySide6.QtWebEngineCore", text, script_rel)
            self.assertIn("--hidden-import PySide6.QtWebEngineWidgets", text, script_rel)
            self.assertIn("--hidden-import PySide6.QtWebChannel", text, script_rel)
            self.assertIn("--exclude-module PyQt6", text, script_rel)
            self.assertIn("THIRD_PARTY_NOTICES.md", text, script_rel)
            self.assertNotIn("--collect-all PySide6", text, script_rel)
            self.assertNotIn("--collect-all PyQt6", text, script_rel)
            self.assertNotIn("--exclude-module PySide6.QtQuick", text, script_rel)
            self.assertNotIn("--exclude-module PySide6.QtQml", text, script_rel)
            for kept_exclude in (
                "--exclude-module PySide6.QtBluetooth",
                "--exclude-module PySide6.QtSensors",
                "--exclude-module PySide6.QtNfc",
                "--exclude-module PySide6.QtTest",
            ):
                self.assertIn(kept_exclude, text, f"{script_rel} missing {kept_exclude}")

    def test_install_ps1_registry_uninstall_and_docs_html_uninstall_ui(self):
        ps1_path = os.path.join(REPO_ROOT, "install.ps1")
        with open(ps1_path, "r", encoding="utf-8") as fh:
            ps1 = fh.read()

        self.assertIn(r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Multi-Writer", ps1)
        for reg_name in (
            '"DisplayName"',
            '"DisplayVersion"',
            '"Publisher"',
            '"DisplayIcon"',
            '"InstallLocation"',
            '"NoModify"',
            '"NoRepair"',
            '"UninstallString"',
        ):
            self.assertIn(reg_name, ps1)
        self.assertIn("Uninstall Multi-Writer.lnk", ps1)
        self.assertIn("GetFolderPath('MyDocuments')", ps1)
        self.assertIn(".bak.", ps1)

        with open(os.path.join(REPO_ROOT, "docs", "index.html"), "r", encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn("uninstall.ps1", html)
        self.assertIn("uninstall.sh", html)
        self.assertIn("switchTerminalMode", html)
        self.assertIn("Documents/Multi-Writer Projects", html)
        self.assertIn("Multi-Writer-Windows-OfflineAI.zip", html)
        self.assertIn("Multi-Writer-macOS-OfflineAI.zip", html)
        self.assertIn("Multi-Writer-Linux-OfflineAI.tar.gz", html)
        self.assertIn("smollm2:1.7b", html)
        self.assertIn("smollm2:360m", html)
        self.assertIn("granite3.1-dense:2b", html)

        with open(os.path.join(REPO_ROOT, "uninstall.ps1"), "r", encoding="utf-8") as fh:
            unins_ps1 = fh.read()
        self.assertIn(r'Multi-Writer\ollama_models', unins_ps1)
        self.assertIn(r'Multi-Writer\ollama_bundle', unins_ps1)

        with open(os.path.join(REPO_ROOT, "uninstall.sh"), "r", encoding="utf-8") as fh:
            unins_sh = fh.read()
        self.assertIn("$HOME/.local/share/multi-writer/ollama_models", unins_sh)
        self.assertIn("$HOME/Library/Application Support/Multi-Writer/ollama_models", unins_sh)

    def test_strictly_rootless_installers_no_sudo_or_admin(self):
        """Verify install.sh and install.ps1 are 100% rootless (zero sudo, zero HKLM, zero RunAs)."""
        for sh_rel in ("install.sh", "docs/install.sh"):
            with open(os.path.join(REPO_ROOT, sh_rel), "r", encoding="utf-8") as fh:
                sh_text = fh.read()
            self.assertIsNone(
                re.search(r"\bsudo\b", sh_text),
                f"Rootless violation: 'sudo' found in {sh_rel}",
            )
            self.assertIn('APPS_DIR="$HOME/Applications"', sh_text, sh_rel)
            self.assertNotIn('APPS_DIR="/Applications"', sh_text, sh_rel)
            self.assertIn('INSTALL_DIR="$HOME/.local/share/multi-writer"', sh_text, sh_rel)

        for ps_rel in ("install.ps1", "docs/install.ps1"):
            with open(os.path.join(REPO_ROOT, ps_rel), "r", encoding="utf-8") as fh:
                ps_text = fh.read()
            self.assertNotIn("HKLM", ps_text, f"Rootless violation: 'HKLM' found in {ps_rel}")
            self.assertIsNone(
                re.search(r"-Verb\s+RunAs", ps_text, re.IGNORECASE),
                f"Rootless violation: '-Verb RunAs' found in {ps_rel}",
            )
            self.assertIn("HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Multi-Writer", ps_text, ps_rel)


class TestOfflineOllamaBundleBuilder(unittest.TestCase):
    """Verify scripts/bundle_offline_ollama.py dry-run, CPU-only eco stripping, traversal guards, and provenance."""

    @classmethod
    def setUpClass(cls):
        scripts_dir = os.path.join(REPO_ROOT, "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import bundle_offline_ollama as mod
        cls.bundle_mod = mod

    def test_dry_run_cli_all_platforms_no_network(self):
        script_path = os.path.join(REPO_ROOT, "scripts", "bundle_offline_ollama.py")
        expected_assets = {
            "windows": "ollama-windows-amd64.zip",
            "macos": "ollama-darwin.tgz",
            "linux": "ollama-linux-amd64.tar.zst",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            for plat, first_asset in expected_assets.items():
                out_dir = os.path.join(tmp_dir, f"bundle_{plat}")
                proc = subprocess.run(
                    [
                        sys.executable,
                        script_path,
                        "--out-dir",
                        out_dir,
                        "--platform",
                        plat,
                        "--cpu-only-eco",
                        "--dry-run",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, f"dry-run failed for {plat}: {proc.stderr}")
                plan = json.loads(proc.stdout)
                self.assertTrue(plan["dry_run"])
                self.assertEqual(plan["platform"], plat)
                self.assertEqual(plan["model"], "smollm2:1.7b")
                self.assertEqual(plan["model_origin"], "Hugging Face (USA/France)")
                self.assertTrue(plan["commercial_safe"])
                self.assertTrue(plan["cpu_only_eco"])
                self.assertTrue(plan["airgapped_ready"])
                self.assertIn(first_asset, plan["asset_candidates"])
                self.assertEqual(plan["licenses"]["Ollama"], "MIT")
                self.assertEqual(plan["licenses"]["SmolLM2"], "Apache-2.0")
                # Dry-run must not create files or download anything
                self.assertFalse(os.path.exists(out_dir))

    def test_cpu_only_eco_gpu_stripping_filter(self):
        mod = self.bundle_mod
        # Must keep CPU binaries and ggml CPU libraries
        kept = [
            "ollama.exe",
            "bin/ollama",
            "lib/ollama/libggml-base.so",
            "lib/ollama/libggml-cpu-haswell.so",
            "lib/ollama/ggml-base.dll",
            "lib/ollama/ggml-cpu-sse42.dll",
        ]
        for path in kept:
            self.assertFalse(mod.should_strip_for_cpu_eco(path, cpu_only_eco=True), f"Should keep {path}")

        # Must strip CUDA, cuBLAS, cudart, ROCm, hipBLAS, rocBLAS, Vulkan
        stripped = [
            "lib/ollama/cuda_v12/libggml-cuda.so",
            "lib/ollama/cuda_v12/cublas64_12.dll",
            "lib/ollama/cuda_v12/cudart64_12.dll",
            "lib/ollama/rocm/libggml-rocm.so",
            "lib/ollama/rocm/libhipblas.so",
            "lib/ollama/rocm/rocblas/library/TensileLibrary.dat",
            "lib/ollama/libggml-vulkan.so",
            "lib/ollama/ggml-vulkan.dll",
        ]
        for path in stripped:
            self.assertTrue(mod.should_strip_for_cpu_eco(path, cpu_only_eco=True), f"Should strip {path}")
            self.assertFalse(mod.should_strip_for_cpu_eco(path, cpu_only_eco=False), f"Should keep when eco disabled: {path}")

    def test_safe_zip_and_tar_extraction_filters_gpu_and_blocks_traversal(self):
        mod = self.bundle_mod
        with tempfile.TemporaryDirectory() as tmp_dir:
            # 1. Clean Windows zip with CPU libs + GPU libs
            win_zip = os.path.join(tmp_dir, "ollama-windows-amd64.zip")
            with zipfile.ZipFile(win_zip, "w") as zf:
                zf.writestr("ollama.exe", b"MZ-fake-exe")
                zf.writestr("lib/ollama/ggml-base.dll", b"cpu-base")
                zf.writestr("lib/ollama/ggml-cpu-x64.dll", b"cpu-runner")
                zf.writestr("lib/ollama/cuda_v12/cublas64_12.dll", b"huge-cuda-blob")
                zf.writestr("lib/ollama/rocm/hipblas.dll", b"huge-rocm-blob")
                zf.writestr("lib/ollama/ggml-vulkan.dll", b"vulkan-blob")

            win_out = os.path.join(tmp_dir, "win_bundle")
            stats = mod.extract_ollama_archive_safe(win_zip, win_out, "windows", cpu_only_eco=True)
            self.assertEqual(stats["stripped_count"], 3)
            self.assertTrue(os.path.isfile(os.path.join(win_out, "bin", "ollama.exe")))
            self.assertTrue(os.path.isfile(os.path.join(win_out, "lib", "ollama", "ggml-base.dll")))
            self.assertTrue(os.path.isfile(os.path.join(win_out, "lib", "ollama", "ggml-cpu-x64.dll")))
            self.assertFalse(os.path.exists(os.path.join(win_out, "lib", "ollama", "cuda_v12")))
            self.assertFalse(os.path.exists(os.path.join(win_out, "lib", "ollama", "rocm")))
            self.assertFalse(os.path.exists(os.path.join(win_out, "lib", "ollama", "ggml-vulkan.dll")))

            # Write manifest and verify fields
            manifest = mod.write_bundle_manifest(
                win_out,
                ollama_release_tag="v0.6.5",
                model="smollm2:1.7b",
                cpu_only_eco=True,
                target_platform="windows",
                asset_name="ollama-windows-amd64.zip",
                stripped_gpu_files=stats["stripped_count"],
            )
            self.assertTrue(os.path.isfile(os.path.join(win_out, "BUNDLE_MANIFEST.json")))
            self.assertEqual(manifest["ollama_release_tag"], "v0.6.5")
            self.assertEqual(manifest["model"], "smollm2:1.7b")
            self.assertEqual(manifest["model_origin"], "Hugging Face (USA/France)")
            self.assertTrue(manifest["commercial_safe"])
            self.assertTrue(manifest["cpu_only_eco"])
            self.assertTrue(manifest["airgapped_ready"])
            self.assertEqual(manifest["licenses"], {"Ollama": "MIT", "SmolLM2": "Apache-2.0"})

            # 2. Zip-slip traversal MUST raise ValueError
            evil_zip = os.path.join(tmp_dir, "evil.zip")
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../escape.txt", b"pwned")
            with self.assertRaises(ValueError):
                mod.extract_ollama_archive_safe(evil_zip, os.path.join(tmp_dir, "evil_win_out"), "windows")

            # 3. Tar traversal MUST raise ValueError
            evil_tgz = os.path.join(tmp_dir, "evil.tgz")
            with tarfile.open(evil_tgz, "w:gz") as tf:
                payload = b"pwned"
                info = tarfile.TarInfo(name="../../escape.sh")
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))
            with self.assertRaises(ValueError):
                mod.extract_ollama_archive_safe(evil_tgz, os.path.join(tmp_dir, "evil_tar_out"), "linux")

    def test_tar_zst_streaming_drains_trailing_zero_padding_without_sigpipe(self):
        """Regression test: .tar.zst streaming must drain trailing tar zero-padding blocks before closing stdout."""
        mod = self.bundle_mod
        with tempfile.TemporaryDirectory() as tmp_dir:
            # Build a real tar stream followed by 256 KB of trailing zero-padding blocks (> OS pipe buffer)
            padded_tar_zst = os.path.join(tmp_dir, "ollama-linux-amd64.tar.zst")
            tar_buf = io.BytesIO()
            with tarfile.open(fileobj=tar_buf, mode="w:") as tf:
                for name, data in (
                    ("bin/ollama", b"#!/bin/sh\necho ollama\n"),
                    ("lib/ollama/libggml-base.so", b"cpu-base"),
                    ("lib/ollama/libggml-cpu-x64.so", b"cpu-x64"),
                    ("lib/ollama/cuda_v12/libggml-cuda.so", b"huge-cuda"),
                    ("lib/ollama/rocm/libhipblas.so", b"huge-rocm"),
                ):
                    info = tarfile.TarInfo(name=name)
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data))
            with open(padded_tar_zst, "wb") as fh:
                fh.write(tar_buf.getvalue())
                fh.write(b"\x00" * (256 * 1024))

            # Cross-platform fake zstd -dc subprocess that writes 8 KB chunks and fails on BrokenPipeError
            fake_zstd_py = os.path.join(tmp_dir, "fake_zstd.py")
            with open(fake_zstd_py, "w", encoding="utf-8") as fh:
                fh.write(
                    "import sys\n"
                    "path = sys.argv[-1]\n"
                    "with open(path, 'rb') as src:\n"
                    "    while True:\n"
                    "        chunk = src.read(8192)\n"
                    "        if not chunk:\n"
                    "            break\n"
                    "        sys.stdout.buffer.write(chunk)\n"
                    "        sys.stdout.buffer.flush()\n"
                )

            real_popen = subprocess.Popen

            def fake_popen(cmd, *args, **kwargs):
                if cmd and cmd[0] == "FAKE_ZSTD_BIN":
                    return real_popen([sys.executable, fake_zstd_py, *cmd[1:]], *args, **kwargs)
                return real_popen(cmd, *args, **kwargs)

            out_dir = os.path.join(tmp_dir, "zst_out")
            with mock.patch.object(mod.shutil, "which", side_effect=lambda name: "FAKE_ZSTD_BIN" if name == "zstd" else None), \
                 mock.patch.object(mod.subprocess, "Popen", side_effect=fake_popen):
                stats = mod.extract_ollama_archive_safe(padded_tar_zst, out_dir, "linux", cpu_only_eco=True)

            self.assertEqual(stats["stripped_count"], 2)
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "bin", "ollama")))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "lib", "ollama", "libggml-base.so")))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "lib", "ollama", "libggml-cpu-x64.so")))
            self.assertFalse(os.path.exists(os.path.join(out_dir, "lib", "ollama", "cuda_v12")))
            self.assertFalse(os.path.exists(os.path.join(out_dir, "lib", "ollama", "rocm")))

            # Also verify a traversal entry inside a streamed .tar.zst raises ValueError cleanly
            evil_tar_zst = os.path.join(tmp_dir, "evil.tar.zst")
            evil_buf = io.BytesIO()
            with tarfile.open(fileobj=evil_buf, mode="w:") as tf:
                payload = b"pwned"
                info = tarfile.TarInfo(name="../escape_zst.sh")
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))
            with open(evil_tar_zst, "wb") as fh:
                fh.write(evil_buf.getvalue())
                fh.write(b"\x00" * (128 * 1024))

            with mock.patch.object(mod.shutil, "which", side_effect=lambda name: "FAKE_ZSTD_BIN" if name == "zstd" else None), \
                 mock.patch.object(mod.subprocess, "Popen", side_effect=fake_popen):
                with self.assertRaises(ValueError):
                    mod.extract_ollama_archive_safe(evil_tar_zst, os.path.join(tmp_dir, "evil_zst_out"), "linux")

    def test_trusted_model_provenance_no_untrusted_models_in_bundle_ci_or_docs(self):
        disallowed_prefixes = (
            "".join(["q", "w", "e", "n"]),
            "".join(["d", "e", "e", "p", "s", "e", "e", "k"]),
            "".join(["b", "a", "i", "c", "h", "u", "a", "n"]),
            "".join(["c", "h", "a", "t", "g", "l", "m"]),
        )
        checked_files = (
            "scripts/bundle_offline_ollama.py",
            ".github/workflows/build-release.yml",
            "docs/index.html",
            "index.html",
            "README.md",
        )
        for rel in checked_files:
            with open(os.path.join(REPO_ROOT, rel), "r", encoding="utf-8") as fh:
                lower_text = fh.read().lower()
            for token in disallowed_prefixes:
                self.assertNotIn(token, lower_text, f"Disallowed model token found in {rel}")


if __name__ == "__main__":
    unittest.main()
