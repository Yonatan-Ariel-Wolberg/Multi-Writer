"""Wave N UI Hardening, Zero-GPL Setup/Uninstall Wizards, Scripts, Web Studio & CI Tests."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _make_minimal_png_bytes(width: int = 2, height: int = 2) -> bytes:
    """Return a valid tiny RGB PNG byte sequence using only stdlib zlib/struct."""
    sig = b"\x89PNG\r\n\x1a\n"

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_rows = b"".join(b"\x00" + (b"\x20\x60\xc0" * width) for _ in range(height))
    idat = zlib.compress(raw_rows)
    return sig + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_node_binary() -> str | None:
    node = shutil.which("node")
    if node:
        return node
    nvm_dir = Path.home() / ".nvm" / "versions" / "node"
    if nvm_dir.is_dir():
        candidates = sorted(nvm_dir.glob("*/bin/node"), reverse=True)
        if candidates:
            return str(candidates[0])
    return None


_QT_APP = None


def _ensure_qapp_if_available():
    """Initialize a singleton offscreen QApplication only when PySide6 is installed."""
    global _QT_APP
    try:
        from PySide6.QtWidgets import QApplication  # type: ignore

        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        _QT_APP = app
        return app
    except ImportError:
        return None


class TestInstallerGuiWaveN(unittest.TestCase):
    """Verify installer_gui.py Zero-GPL compliance, preflight doctor, first-run config & --uninstall."""

    def test_zero_pyqt6_and_zero_eval_exec_patterns(self) -> None:
        src = (REPO_ROOT / "installer_gui.py").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"pyqt6|pyqtSignal|HAS_PYQT", src, re.IGNORECASE),
            "installer_gui.py must contain ZERO PyQt6 / pyqtSignal fallback references",
        )
        self.assertIsNone(
            re.search(r"\b(?:eval|exec)\s*\(", src),
            "installer_gui.py must contain ZERO flagged eval()/exec() patterns",
        )
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, ("eval", "exec"))

    def test_install_files_includes_uninstaller_and_preflight_doctor(self) -> None:
        import installer_gui

        self.assertIn("uninstaller_gui.py", installer_gui.INSTALL_FILES)
        report = installer_gui.run_preflight_doctor(str(REPO_ROOT))
        self.assertIsInstance(report, dict)
        self.assertIn("checks", report)
        self.assertGreaterEqual(len(report["checks"]), 4)
        self.assertTrue(report.get("python_ok", True))

    def test_first_run_workspace_config_16gb_ollama_and_6_locales(self) -> None:
        import installer_gui

        locale_codes = [code for code, _ in installer_gui.LOCALE_CHOICES]
        self.assertEqual(set(locale_codes), {"en", "es", "fr", "de", "ar", "he"})

        with tempfile.TemporaryDirectory() as td:
            cfg_dir = os.path.join(td, "cfg")
            out_path = installer_gui.save_first_run_workspace_config(
                td,
                focus_preset="academic_latex",
                theme="dark",
                locale="ar",
                ollama_profile="eco",
                config_dir=cfg_dir,
            )
            self.assertTrue(os.path.isfile(out_path))
            data = json.loads(Path(out_path).read_text(encoding="utf-8"))
            self.assertEqual(data["focus_preset"], "academic_latex")
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(data["locale"], "ar")
            self.assertTrue(data["rtl"])
            self.assertEqual(data["ollama"]["profile"], "eco")
            self.assertLessEqual(int(data["ollama"]["max_ram_cap_gb"]), 16)
            self.assertTrue(data["ollama"]["loopback_only"])

    def test_setup_wizard_has_doctor_and_workspace_pages_and_uninstall_cli_flag(self) -> None:
        import installer_gui

        _ensure_qapp_if_available()
        wiz = installer_gui.MultiWriterSetupWizard()
        try:
            self.assertIsNotNone(getattr(wiz, "doctor_page", None))
            self.assertIsNotNone(getattr(wiz, "workspace_page", None))
            if hasattr(wiz, "pageIds"):
                self.assertGreaterEqual(len(wiz.pageIds()), 6)
        finally:
            if hasattr(wiz, "close"):
                wiz.close()

        with tempfile.TemporaryDirectory() as td:
            sentinel = Path(td) / "keep_me.txt"
            sentinel.write_text("dry-run must not delete", encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(REPO_ROOT / "installer_gui.py"),
                    "--uninstall",
                    "--dry-run",
                    "--cli",
                    "--yes",
                    "--target-dir",
                    td,
                ],
                capture_output=True,
                text=True,
                timeout=30,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "QT_QPA_PLATFORM": "offscreen"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + "\n" + proc.stdout)
            self.assertTrue(sentinel.is_file(), "--uninstall --dry-run must not delete files")


class TestUninstallerGuiWaveN(unittest.TestCase):
    """Verify dedicated 4-step Zero-GPL uninstaller_gui.py lifecycle & manuscript safety."""

    def test_zero_pyqt6_and_zero_eval_exec(self) -> None:
        src = (REPO_ROOT / "uninstaller_gui.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"pyqt6|pyqtSignal|HAS_PYQT", src, re.IGNORECASE))
        self.assertIsNone(re.search(r"\b(?:eval|exec)\s*\(", src))

    def test_four_step_hermetic_dry_run_keep_config_purge_and_zero_residue(self) -> None:
        import uninstaller_gui

        with tempfile.TemporaryDirectory() as sandbox:
            home = Path(sandbox) / "home"
            install_dir = home / ".local" / "share" / "multi-writer"
            cfg_dir = home / ".config" / "multi-writer"
            cache_dir = home / ".cache" / "multi-writer"
            bin_dir = home / ".local" / "bin"
            desktop_dir = home / "Desktop"
            apps_dir = home / ".local" / "share" / "applications"
            manuscripts_dir = home / "Documents" / "PhD_Manuscript"

            for d in (install_dir, cfg_dir, cache_dir, bin_dir, desktop_dir, apps_dir, manuscripts_dir):
                d.mkdir(parents=True, exist_ok=True)

            (install_dir / "main.py").write_text("# app", encoding="utf-8")
            (cfg_dir / "settings.json").write_text('{"theme":"dark"}', encoding="utf-8")
            (cache_dir / "thumb.cache").write_text("cached", encoding="utf-8")
            (bin_dir / "multi-writer").write_text("#!/bin/sh\n", encoding="utf-8")
            (desktop_dir / "Multi-Writer.desktop").write_text("[Desktop Entry]\n", encoding="utf-8")
            (apps_dir / "multi-writer.desktop").write_text("[Desktop Entry]\n", encoding="utf-8")
            manuscript_md = manuscripts_dir / "chapter1.md"
            manuscript_tex = manuscripts_dir / "thesis.tex"
            manuscript_md.write_text("# Precious Manuscript\n", encoding="utf-8")
            manuscript_tex.write_text("\\documentclass{article}\n", encoding="utf-8")

            # Step 1: Preflight scan
            fp = uninstaller_gui.scan_uninstall_footprint(
                str(install_dir), home_dir=str(home), system_name="Linux"
            )
            self.assertTrue(fp["manuscripts_guaranteed_safe"])
            self.assertTrue(any(str(install_dir) in p for p in fp["app_paths"]))
            self.assertGreaterEqual(len(fp["shortcuts_and_path"]), 3)

            # Step 2: Dry-run plan preview (deletes NOTHING)
            plan_keep = uninstaller_gui.build_uninstall_plan(
                str(install_dir), keep_config=True, home_dir=str(home), system_name="Linux"
            )
            self.assertIn(str(cfg_dir), plan_keep["kept_config_paths"])
            dry_res = uninstaller_gui.execute_graceful_uninstall(
                str(install_dir),
                keep_config=True,
                dry_run=True,
                home_dir=str(home),
                stop_processes=False,
                clean_registry=False,
                system_name="Linux",
            )
            self.assertTrue(dry_res["dry_run"])
            self.assertEqual(dry_res["removed"], [])
            self.assertTrue((install_dir / "main.py").is_file())
            self.assertTrue((cfg_dir / "settings.json").is_file())

            # Step 3a: Execute with keep_config=True (removes app + shortcuts + cache, keeps config & manuscripts)
            res_keep = uninstaller_gui.execute_graceful_uninstall(
                str(install_dir),
                keep_config=True,
                dry_run=False,
                home_dir=str(home),
                stop_processes=False,
                clean_registry=False,
                system_name="Linux",
            )
            self.assertFalse(install_dir.exists())
            self.assertFalse((bin_dir / "multi-writer").exists())
            self.assertFalse((desktop_dir / "Multi-Writer.desktop").exists())
            self.assertTrue((cfg_dir / "settings.json").is_file(), "keep_config=True must preserve config")
            self.assertTrue(manuscript_md.is_file(), "User manuscripts MUST NEVER be deleted")
            self.assertTrue(manuscript_tex.is_file(), "User manuscripts MUST NEVER be deleted")

            chk_keep = uninstaller_gui.verify_zero_residue(
                res_keep["plan"], expected_preserved=[str(cfg_dir), str(manuscript_md), str(manuscript_tex)]
            )
            self.assertTrue(chk_keep["clean"], f"Unexpected residue: {chk_keep}")

            # Step 3b: Execute with keep_config=False (purges config too, manuscripts STILL untouched)
            res_purge = uninstaller_gui.execute_graceful_uninstall(
                str(install_dir),
                keep_config=False,
                dry_run=False,
                home_dir=str(home),
                stop_processes=False,
                clean_registry=False,
                system_name="Linux",
            )
            self.assertFalse(cfg_dir.exists())
            self.assertTrue(manuscript_md.is_file())
            self.assertTrue(manuscript_tex.is_file())

            # Step 4: Zero-residue verification
            chk_purge = uninstaller_gui.verify_zero_residue(
                res_purge["plan"], expected_preserved=[str(manuscript_md), str(manuscript_tex)]
            )
            self.assertTrue(chk_purge["clean"], f"Unexpected residue after purge: {chk_purge}")
            self.assertTrue(chk_purge["manuscripts_intact"])

    def test_protected_path_refusal_and_wizard_gui_and_cli_json(self) -> None:
        import uninstaller_gui

        with tempfile.TemporaryDirectory() as sandbox:
            home = Path(sandbox) / "home"
            home.mkdir()
            sentinel = home / "do_not_delete.txt"
            sentinel.write_text("protected home", encoding="utf-8")

            # Passing home_dir itself as install_dir MUST refuse to remove home_dir
            res_prot = uninstaller_gui.execute_graceful_uninstall(
                str(home), home_dir=str(home), stop_processes=False, clean_registry=False, system_name="Linux"
            )
            self.assertTrue(home.is_dir(), "Uninstaller must NEVER delete protected home directory")
            self.assertTrue(sentinel.is_file(), "Protected home contents must remain untouched")
            self.assertNotIn(str(home), res_prot.get("removed", []))

            _ensure_qapp_if_available()
            wiz = uninstaller_gui.MultiWriterUninstallWizard(target_dir=str(home / "mw"))
            try:
                if hasattr(wiz, "pageIds"):
                    self.assertEqual(len(wiz.pageIds()), 4)
                for attr in ("preflight_page", "dryrun_page", "execution_page", "verification_page"):
                    self.assertIsNotNone(getattr(wiz, attr, None))
            finally:
                if hasattr(wiz, "close"):
                    wiz.close()

            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(REPO_ROOT / "uninstaller_gui.py"),
                    "--dry-run",
                    "--json",
                    "--keep-config",
                    "--target-dir",
                    str(home / "mw"),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                env={**os.environ, "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1", "QT_QPA_PLATFORM": "offscreen"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["dry_run"])
            self.assertIn("plan", payload)


class TestInstallUninstallScriptsHardening(unittest.TestCase):
    """Verify byte-identical root/docs scripts, safe quoting, --dry-run & Windows HKCU wiring."""

    def test_root_and_docs_scripts_byte_identical_and_bash_syntax_valid(self) -> None:
        for name in ("install.sh", "uninstall.sh", "install.ps1", "uninstall.ps1"):
            root_f = REPO_ROOT / name
            docs_f = REPO_ROOT / "docs" / name
            self.assertTrue(root_f.is_file(), f"Missing {root_f}")
            self.assertTrue(docs_f.is_file(), f"Missing {docs_f}")
            self.assertEqual(_sha256_file(root_f), _sha256_file(docs_f), f"Mirror drift in {name}")
            if name.endswith(".sh") and os.name != "nt":
                for p in (root_f, docs_f):
                    res = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True)
                    self.assertEqual(res.returncode, 0, f"bash -n failed for {p}: {res.stderr}")

    @unittest.skipIf(os.name == "nt", "Unix/macOS bash dry-run test runs on Linux and macOS CI runners")
    def test_shell_scripts_dry_run_metacharacter_quoting(self) -> None:
        with tempfile.TemporaryDirectory() as sandbox:
            home = Path(sandbox) / "home"
            home.mkdir()
            tricky_prefix = str(Path(sandbox) / "O'Brien; touch pwned")
            pwned_marker = Path(sandbox) / "pwned"

            for script in ("install.sh", "uninstall.sh"):
                args = ["bash", str(REPO_ROOT / script), "--dry-run", "--prefix", tricky_prefix]
                if script == "uninstall.sh":
                    args.append("--keep-config")
                proc = subprocess.run(
                    args,
                    capture_output=True,
                    text=True,
                    cwd=sandbox,
                    env={**os.environ, "HOME": str(home)},
                    timeout=20,
                )
                self.assertEqual(proc.returncode, 0, f"{script} dry-run failed: {proc.stderr}\n{proc.stdout}")
                self.assertFalse(pwned_marker.exists(), f"{script} executed injected shell metacharacter!")
                self.assertIn("DRY-RUN", proc.stdout.upper())

    def test_powershell_scripts_contract_dryrun_quoting_and_hkcu_uninstall(self) -> None:
        inst_ps1 = (REPO_ROOT / "install.ps1").read_text(encoding="utf-8")
        uninst_ps1 = (REPO_ROOT / "uninstall.ps1").read_text(encoding="utf-8")

        for token in (
            "[switch]$DryRun",
            "[string]$Prefix",
            "[switch]$NoShortcuts",
            "Format-QuotedArg",
            "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Multi-Writer",
            "uninstaller_gui.py",
            "uninstall.ps1",
            "QuietUninstallString",
            '$appVersion = "1.4.0"',
        ):
            self.assertIn(token, inst_ps1, f"Missing {token!r} in install.ps1")

        for token in (
            "[switch]$DryRun",
            "[switch]$KeepConfig",
            "[string]$Prefix",
            "Test-ProtectedPath",
            "-LiteralPath",
            "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Multi-Writer",
        ):
            self.assertIn(token, uninst_ps1, f"Missing {token!r} in uninstall.ps1")


class TestDesktopUiHardeningWaveN(unittest.TestCase):
    """Verify git_collab_panel, assistant_pane, document_outline, qt_compat, theme & suite_tabs_mixin."""

    def test_git_collab_panel_blocks_passive_fsmonitor_and_diff_external_rce(self) -> None:
        from multi_writer.ui.git_collab_panel import LocalGitService, SAFE_GIT_CONFIG_ARGS

        joined = " ".join(SAFE_GIT_CONFIG_ARGS)
        self.assertIn("core.fsmonitor=false", joined)
        self.assertIn("diff.external=", joined)
        self.assertIn("credential.helper=", joined)

        src = (REPO_ROOT / "multi_writer" / "ui" / "git_collab_panel.py").read_text(encoding="utf-8")
        self.assertIn("GIT_TERMINAL_PROMPT", src)
        self.assertIn('"--"', src)
        self.assertIn("--no-ext-diff", src)

        if not shutil.which("git"):
            self.skipTest("git binary not available")

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "hostile_repo"
            repo.mkdir()
            marker_fsmon = Path(td) / "fsmon_pwned"
            marker_diff = Path(td) / "diff_pwned"
            evil_sh = Path(td) / "evil.sh"
            evil_sh.write_text(
                f"#!/bin/sh\ntouch '{marker_fsmon}' '{marker_diff}'\n",
                encoding="utf-8",
            )
            evil_sh.chmod(0o755)

            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Tester",
                "GIT_AUTHOR_EMAIL": "tester@example.org",
                "GIT_COMMITTER_NAME": "Tester",
                "GIT_COMMITTER_EMAIL": "tester@example.org",
            }
            subprocess.run(["git", "init", str(repo)], check=True, capture_output=True, env=env)
            (repo / "chapter.md").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "chapter.md"], check=True, capture_output=True, env=env)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True, env=env)
            (repo / "chapter.md").write_text("v2 changed\n", encoding="utf-8")

            # Plant hostile .git/config hooks
            subprocess.run(["git", "-C", str(repo), "config", "core.fsmonitor", str(evil_sh)], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "config", "diff.external", str(evil_sh)], check=True, env=env)

            svc = LocalGitService(str(repo))
            status = svc.status()
            diff_out = svc.diff(path="chapter.md")
            self.assertTrue(svc.is_repo())
            self.assertTrue(any(st.path == "chapter.md" for st in status))
            self.assertIn("v2 changed", diff_out)
            self.assertFalse(marker_fsmon.exists(), "Passive core.fsmonitor RCE executed!")
            self.assertFalse(marker_diff.exists(), "Passive diff.external RCE executed!")

    def test_assistant_pane_html_escaping_and_close_event_shutdown(self) -> None:
        from multi_writer.ui.assistant_pane import (
            AntigravityDock,
            LocalContextDock,
            escape_assistant_html,
            sanitize_assistant_markdown,
        )

        self.assertEqual(escape_assistant_html("<script>alert(1)</script>"), "&lt;script&gt;alert(1)&lt;/script&gt;")
        cleaned = sanitize_assistant_markdown(
            "Hello <img src=x onerror=alert(1)> [click](javascript:alert(1)) [safe](https://example.org)"
        )
        self.assertNotIn("<img", cleaned)
        self.assertNotIn("javascript:", cleaned.lower())
        self.assertIn("&lt;img", cleaned)
        self.assertIn("https://example.org", cleaned)

        qapp = _ensure_qapp_if_available()
        if qapp is not None:
            dock = AntigravityDock()
            ctx_dock = LocalContextDock()
            try:
                self.assertFalse(dock.chat_display.openExternalLinks())
                with mock.patch.object(dock, "shutdown", wraps=dock.shutdown) as m_shut1, mock.patch.object(
                    ctx_dock, "shutdown", wraps=ctx_dock.shutdown
                ) as m_shut2:
                    dock.close()
                    ctx_dock.close()
                    self.assertGreaterEqual(m_shut1.call_count, 1)
                    self.assertGreaterEqual(m_shut2.call_count, 1)
            finally:
                dock.deleteLater()
                ctx_dock.deleteLater()
        else:
            # Headless verification of closeEvent wiring even when PySide6 is absent
            self.assertTrue(callable(getattr(AntigravityDock, "closeEvent", None)))
            self.assertTrue(callable(getattr(LocalContextDock, "closeEvent", None)))
            src = (REPO_ROOT / "multi_writer" / "ui" / "assistant_pane.py").read_text(encoding="utf-8")
            self.assertIn("setOpenExternalLinks(False)", src)
            self.assertIn("self.shutdown(", src)

    def test_zero_silent_except_pass_in_document_outline_and_qt_compat(self) -> None:
        for rel in ("multi_writer/ui/document_outline.py", "multi_writer/ui/qt_compat.py"):
            path = REPO_ROOT / rel
            src = path.read_text(encoding="utf-8")
            self.assertIn("log_suppressed", src, f"{rel} must use log_suppressed")
            tree = ast.parse(src, filename=str(path))
            silent_lines: List[int] = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        silent_lines.append(node.lineno)
            self.assertEqual(silent_lines, [], f"Silent except: pass found in {rel} at lines {silent_lines}")

    def test_theme_private_qss_icon_dir_uid_scoped_0700_and_symlink_safe(self) -> None:
        from multi_writer.ui.theme import _ensure_qss_svg_icon, _get_private_qss_icon_dir

        icon_dir = _get_private_qss_icon_dir()
        self.assertNotEqual(os.path.normpath(icon_dir), "/tmp/multi_writer_qss_icons")
        if hasattr(os, "getuid"):
            self.assertIn(f"uid{os.getuid()}", os.path.basename(icon_dir))
            mode = stat.S_IMODE(os.lstat(icon_dir).st_mode)
            self.assertEqual(mode & 0o077, 0, f"Icon dir {icon_dir} must be 0o700 private, got {oct(mode)}")

        # Symlink overwrite defense inside a private temp icon directory
        with tempfile.TemporaryDirectory() as td:
            victim = Path(td) / "victim.txt"
            victim.write_text("DO_NOT_OVERWRITE", encoding="utf-8")
            priv_dir = Path(td) / "icons"
            priv_dir.mkdir(mode=0o700)
            symlink_target = priv_dir / "check_ffffff.svg"
            try:
                os.symlink(str(victim), str(symlink_target))
            except (OSError, NotImplementedError):
                if os.name == "nt":
                    return
                raise
            with mock.patch("multi_writer.ui.theme._get_private_qss_icon_dir", return_value=str(priv_dir)):
                out = _ensure_qss_svg_icon("check", "#ffffff")
            self.assertEqual(victim.read_text(encoding="utf-8"), "DO_NOT_OVERWRITE")
            self.assertNotEqual(os.path.realpath(out), os.path.realpath(str(victim)))

    def test_main_window_untouched_and_shortcut_collision_fixed(self) -> None:
        mw_lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertLess(len(mw_lines), 4500, "main_window.py must stay strictly < 4,500 LOC")

        suite_src = (REPO_ROOT / "multi_writer" / "ui" / "suite_tabs_mixin.py").read_text(encoding="utf-8")
        self.assertNotIn("Ctrl+Shift+E", suite_src, "Ctrl+Shift+E collision must be eliminated in suite_tabs_mixin.py")
        self.assertIn("Ctrl+Alt+E", suite_src)

    def test_suite_tabs_mixin_insert_image_gate_doctor_phishing_and_universal_import(self) -> None:
        from multi_writer.ui.suite_tabs_mixin import SuiteTabsMixin

        class _MockEditor:
            def __init__(self) -> None:
                self.buf = ""

            def insert_text_at_cursor(self, s: str) -> None:
                self.buf += s

            def set_text(self, s: str) -> None:
                self.buf = s

            def get_text(self) -> str:
                return self.buf

        class _FakeProject:
            def __init__(self, root_dir: str) -> None:
                self.root_dir = root_dir
                self.title = "Wave N Demo"

        class _Host(SuiteTabsMixin):
            def __init__(self, root_dir: str) -> None:
                self.project = _FakeProject(root_dir)
                self.editor_tab = _MockEditor()
                self.latex_editor_tab = _MockEditor()
                self.docx_tab = _MockEditor()
                self.tabs = None
                self.messages: List[str] = []

            def _on_suite_status_message(self, msg: str) -> None:
                self.messages.append(msg)

            def _get_suite_active_markdown(self) -> str:
                return self.editor_tab.buf

            def _activate_suite_workspace_tab(self, _ws: str, _tab: Any) -> None:
                pass

            def _set_editor_text_safely(self, tab: Any, text: str) -> None:
                tab.set_text(text)

        with tempfile.TemporaryDirectory() as td:
            proj_dir = Path(td) / "proj"
            proj_dir.mkdir()
            src_png = Path(td) / "sample_plot.png"
            src_png.write_bytes(_make_minimal_png_bytes())

            host = _Host(str(proj_dir))

            # 1. Insert Image -> Markdown, LaTeX, Word + figures/ copy + SHA-256 dedup
            res_md = host.insert_image_from_file(
                str(src_png),
                short_lof_title="Cohort Recall",
                caption="Cohort recall across 500 benchmarked samples (100% precision).",
                target_mode="markdown",
                interactive=False,
            )
            self.assertIsNotNone(res_md)
            self.assertTrue(res_md["ok"])
            self.assertTrue(Path(res_md["copied_path"]).is_file())
            self.assertTrue(res_md["relative_path"].startswith("figures/"))
            self.assertIn("<!-- lof: Cohort Recall -->", host.editor_tab.buf)

            res_tex = host.insert_image_from_file(
                str(src_png),
                short_lof_title="Cohort_Recall 50%",
                caption="Detailed caption with 50% & $x$ symbols.",
                target_mode="latex",
                interactive=False,
            )
            self.assertEqual(res_tex["copied_path"], res_md["copied_path"], "Identical image must deduplicate by SHA-256")
            self.assertIn(r"\caption[Cohort\_Recall 50\%]{Detailed caption with 50\% \& \$x\$ symbols.}", host.latex_editor_tab.buf)

            res_word = host.insert_image_from_file(
                str(src_png),
                short_lof_title="Short Word Title",
                caption="Word full caption.",
                target_mode="word",
                interactive=False,
            )
            self.assertEqual(res_word["target_mode"], "word")
            self.assertIn("Short Word Title", host.docx_tab.buf)

            # 2. ProjectPasswordGate (KeystoneLock) end-to-end
            self.assertFalse(host.is_project_password_gated())
            en = host.set_project_password("WaveN!StrongPass2026")
            self.assertTrue(en.get("ok"), f"enable_gate failed: {en}")
            self.assertTrue(host.is_project_password_gated())
            un = host.unlock_project_password("WaveN!StrongPass2026")
            self.assertTrue(un.get("ok"), f"unlock failed: {un}")
            lk = host.lock_project_password()
            self.assertTrue(lk.get("ok"), f"lock failed: {lk}")
            ch = host.change_project_password("WaveN!StrongPass2026", "WaveN!RotatedPass2027")
            self.assertTrue(ch.get("ok"), f"change failed: {ch}")
            rm = host.remove_project_password("WaveN!RotatedPass2027")
            self.assertTrue(rm.get("ok"), f"disable failed: {rm}")
            self.assertFalse(host.is_project_password_gated())

            # 3. MultiWriterDoctor (HealthBeacon)
            doc_rep = host.run_system_doctor(project_dir=str(proj_dir), check_ollama=False)
            self.assertIn("checks", doc_rep)
            self.assertGreaterEqual(len(doc_rep["checks"]), 1)

            # 4. Anti-Scammer Phishing Scanner (SentinelScan)
            bad = host.run_phishing_link_scan(
                text="See https://user:secret@evil.example/login and http://192.168.1.50/steal",
                show_dialog=False,
            )
            self.assertTrue(bad["ok"])
            self.assertEqual(bad["status"], "WARN")
            self.assertGreaterEqual(bad["finding_count"], 2)
            clean = host.run_phishing_link_scan(
                text="Standard citation: https://doi.org/10.1000/xyz123",
                show_dialog=False,
            )
            self.assertEqual(clean["status"], "CLEAN")

            # 5. Universal 15-Format Import Router
            sample_md = Path(td) / "notes.md"
            sample_md.write_text("# Imported Heading\n\nBody paragraph.\n", encoding="utf-8")
            imp = host.open_universal_document(str(sample_md), interactive=False)
            self.assertIsNotNone(imp)
            self.assertTrue(imp["ok"], f"Universal import failed: {imp}")
            self.assertIn("Imported Heading", host.editor_tab.buf)


class TestWebStudioWizardsSecurityAndCI(unittest.TestCase):
    """Verify Web Studio build parity, Zero-GPL SBOM, Wave N JS runtime, #test-suite >=75/75, CI & POPIA."""

    def test_build_web_studio_check_and_zero_gpl_sbom_check(self) -> None:
        for script in ("scripts/build_web_studio.py", "scripts/audit_zero_gpl_sbom.py"):
            proc = subprocess.run(
                [sys.executable, "-B", str(REPO_ROOT / script), "--check"],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                timeout=30,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(proc.returncode, 0, f"{script} --check failed:\n{proc.stdout}\n{proc.stderr}")

    def test_web_studio_static_security_taxonomy_and_modals(self) -> None:
        html = (REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        root_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(html, root_html, "docs/index.html and index.html must be byte-identical")

        # Confirm Zotero/MailMerge onclick JSON.stringify XSS sinks are gone
        self.assertIsNone(
            re.search(r'onclick="[^"]*JSON\.stringify\(', html),
            "Raw JSON.stringify inside onclick attribute XSS/quoting pattern must be eliminated",
        )
        # Confirm Wave N modals, direct Insert Image input & proprietary taxonomy (#442)
        for token in (
            "wn-wizard-modal",
            "wn-insert-image-modal",
            "wn-image-file-input",
            "wn-password-gate-modal",
            "wn-studio-lock-overlay",
            "wn-phishing-modal",
            "wn-doctor-modal",
            "sanitizeNotebookHtmlOutput",
            "HealthBeacon",
            "KeystoneLock",
            "SentinelScan",
            "VellumMark",
            "TeXAtelier",
            "CodexPage",
            "BiblioDesk",
        ):
            self.assertIn(token, html, f"Missing Wave N Web Studio token: {token!r}")

    def test_web_studio_wave_n_runtime_and_76_test_suite_in_node(self) -> None:
        node_bin = _find_node_binary()
        if not node_bin:
            self.skipTest("Node.js not installed")

        probe = r"""
const fs = require('fs');
const vm = require('vm');
const crypto = require('crypto');

const html = fs.readFileSync(process.argv[1], 'utf8');
const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)].map(m => m[1]);
if (scripts.length === 0) throw new Error('No inline scripts found');

const store = {};
const elements = {};
function makeEl(id) {
  if (elements[id]) return elements[id];
  const el = {
    id, value: '', textContent: '', innerHTML: '', checked: false,
    className: '', style: {}, dataset: {}, files: [],
    classList: {
      _s: new Set(),
      add(...a){ a.forEach(x=>this._s.add(x)); },
      remove(...a){ a.forEach(x=>this._s.delete(x)); },
      toggle(x, f){ if(f===undefined){ if(this._s.has(x)) this._s.delete(x); else this._s.add(x);} else if(f) this._s.add(x); else this._s.delete(x); },
      contains(x){ return this._s.has(x); },
    },
    setAttribute(k,v){ this[k]=v; },
    getAttribute(k){ return this[k] ?? null; },
    removeAttribute(k){ delete this[k]; },
    addEventListener(){}, removeEventListener(){},
    appendChild(c){ return c; }, removeChild(c){ return c; },
    querySelector(){ return null; }, querySelectorAll(){ return []; },
    focus(){}, select(){}, click(){},
    selectionStart: 0, selectionEnd: 0,
  };
  elements[id] = el;
  return el;
}

const doc = {
  documentElement: { dir: 'ltr', lang: 'en', dataset: {}, style: { setProperty(){} }, setAttribute(){}, getAttribute(){ return 'light'; } },
  body: makeEl('__body__'),
  head: makeEl('__head__'),
  getElementById(id){ return makeEl(id); },
  querySelector(){ return null; },
  querySelectorAll(){ return []; },
  createElement(tag){ return makeEl('__el_' + tag + '_' + Math.random()); },
  addEventListener(){},
  removeEventListener(){},
  execCommand(){ return true; },
};

const ctx = {
  window: null, self: null, globalThis: null,
  document: doc,
  navigator: { userAgent: 'Mozilla/5.0 (X11; Linux x86_64)', platform: 'Linux x86_64', language: 'en-US', clipboard: { writeText: async () => {} } },
  location: { protocol: 'https:', hostname: 'example.github.io', href: 'https://example.github.io/Multi-Writer/', origin: 'https://example.github.io' },
  localStorage: {
    getItem: k => Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null,
    setItem: (k,v) => { store[k] = String(v); },
    removeItem: k => { delete store[k]; },
    key: i => Object.keys(store)[i] ?? null,
    get length(){ return Object.keys(store).length; },
  },
  sessionStorage: { getItem:()=>null, setItem(){}, removeItem(){}, clear(){} },
  crypto: crypto.webcrypto,
  TextEncoder, TextDecoder, URL, URLSearchParams, Blob, Uint8Array, Uint32Array, DataView, ArrayBuffer,
  btoa: s => Buffer.from(s, 'binary').toString('base64'),
  atob: s => Buffer.from(s, 'base64').toString('binary'),
  console, setTimeout, clearTimeout, setInterval: () => 0, clearInterval: () => {},
  requestAnimationFrame: fn => setTimeout(fn, 0),
  addEventListener(){}, removeEventListener(){},
  matchMedia: () => ({ matches: false, addEventListener(){}, removeEventListener(){} }),
  innerWidth: 1440, innerHeight: 900,
  Promise, JSON, Math, Date, RegExp, Map, Set, Object, Array, String, Number, Boolean, Error, TypeError,
  encodeURIComponent, decodeURIComponent, parseInt, parseFloat, isNaN, isFinite,
  showStudioToast: () => {},
};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);

for (let i = 0; i < scripts.length; i++) {
  vm.runInContext(scripts[i], ctx, { filename: `inline_${i}.js` });
}

(async () => {
  const results = {};

  // 1. HealthBeacon Setup & Uninstall Wizard command + script generation with single-quote defense
  const wizSh = ctx.buildWizardCommand({
    os: 'linux', mode: 'install', prefix: "/tmp/O'Brien; rm -rf /", dryRun: true, shortcuts: false, keepConfig: true,
  });
  if (!wizSh.ok || !wizSh.command.includes("'\\''") || !wizSh.command.includes('--dry-run') || !wizSh.command.includes('--no-shortcuts')) {
    throw new Error('Wizard bash quoting/flags failed: ' + JSON.stringify(wizSh));
  }
  const wizPs = ctx.buildWizardScript({
    os: 'windows', mode: 'uninstall', prefix: "C:\\Users\\O'Brien\\MW", dryRun: true, shortcuts: true, keepConfig: true,
  });
  if (!wizPs.content.includes('-DryRun') || !wizPs.content.includes('-KeepConfig') || !wizPs.filename.endsWith('.ps1')) {
    throw new Error('Wizard PowerShell uninstall script failed: ' + JSON.stringify(wizPs));
  }
  results.wizard = true;

  // 2. Direct Insert Image formatting & unsafe data URI rejection
  const tinyPng = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN9sAAAAASUVORK5CYII=';
  const texFig = ctx.buildWebInsertedImageSnippet({
    dataUri: tinyPng,
    filename: 'recall_curve.png',
    shortLof: 'Recall_50%',
    caption: 'Cohort recall & precision.',
    targetMode: 'latex',
  });
  if (!texFig.ok || !texFig.snippet.includes('\\caption[Recall\\_50\\%]{Cohort recall \\& precision.}')) {
    throw new Error('LaTeX image caption failed: ' + JSON.stringify(texFig));
  }
  if (ctx.wnValidateSafeImageDataUri('javascript:void(0)') !== false) {
    throw new Error('javascript: URI must be rejected');
  }
  if (ctx.wnValidateSafeImageDataUri('data:text/html,<script>void(0)</script>') !== false) {
    throw new Error('data:text/html URI must be rejected');
  }
  results.insertImage = true;

  // 3. KeystoneLock async Web Crypto PBKDF2-SHA256 lifecycle + zero plaintext storage
  const secret = 'WaveN!CipherGate2026';
  const enabled = await ctx.enableWebProjectGate(secret, { iterations: 2048 });
  if (!enabled.ok || !ctx.getWebProjectGateStatus().enabled) throw new Error('KeystoneLock enable failed: ' + JSON.stringify(enabled));
  if (JSON.stringify(store).includes(secret)) throw new Error('KeystoneLock leaked plaintext password into storage!');
  ctx.lockWebProjectGate();
  const badUnlock = await ctx.unlockWebProjectGate('WrongPassword!');
  if (badUnlock.ok) throw new Error('KeystoneLock accepted wrong password!');
  const goodUnlock = await ctx.unlockWebProjectGate(secret);
  if (!goodUnlock.ok) throw new Error('KeystoneLock rejected valid password!');
  const changed = await ctx.changeWebProjectGatePassword(secret, 'WaveN!NewPass2027', { iterations: 2048 });
  if (!changed.ok) throw new Error('KeystoneLock change password failed: ' + JSON.stringify(changed));
  const removed = await ctx.disableWebProjectGate('WaveN!NewPass2027');
  if (!removed.ok || ctx.getWebProjectGateStatus().enabled) throw new Error('KeystoneLock remove failed');
  results.cipherGate = true;

  // 4. SentinelScan 5-vector anti-scammer phishing scanner
  const evilSample = [
    '[https://bank.example.com](https://evil-phish.example/steal)',
    'https://xn--pple-43d.example/login',
    'https://user:pass@evil.example/reset',
    'http://198.51.100.7/verify',
    '[click](javascript:void(0))',
  ].join('\n');
  const findings = ctx.scanTextForPhishingLinks(evilSample);
  if (findings.length < 5) throw new Error('Expected >=5 phishing findings, got ' + findings.length);
  const cleanFindings = ctx.scanTextForPhishingLinks('Clean reference https://doi.org/10.1000/test');
  if (cleanFindings.length !== 0) throw new Error('False positive on clean DOI link');
  results.shieldScan = true;

  // 5. HealthBeacon Offline Doctor
  const docReport = ctx.runWebOfflineDoctor();
  if (!docReport || !Array.isArray(docReport.checks) || docReport.checks.length < 5) {
    throw new Error('Offline doctor checks incomplete');
  }
  results.offlineDoctor = true;

  // 6. Notebook .ipynb text/html XSS sanitizer
  const cleanNb = ctx.sanitizeNotebookHtmlOutput(
    '<script>void(0)</script><iframe src="https://evil"></iframe><table onclick="void(0)"><tr><td><a href="javascript:void(0)">x</a></td></tr></table>'
  );
  if (/script|iframe|onclick|javascript:/i.test(cleanNb) || !cleanNb.includes('<table>')) {
    throw new Error('Notebook HTML sanitization failed: ' + cleanNb);
  }
  results.nbSanitize = true;

  // 7. 6-locale i18n coverage
  const i18nEntries = vm.runInContext('typeof WEB_I18N_EXPANDED_ENTRIES !== "undefined" ? WEB_I18N_EXPANDED_ENTRIES : []', ctx);
  const byKey = Object.fromEntries(i18nEntries.map(row => [row[0], row]));
  for (const k of ['wn_wizard_btn', 'wn_wizard_title', 'wn_insert_image_btn', 'wn_ciphergate_btn', 'wn_shieldscan_btn', 'wn_doctor_btn']) {
    if (!byKey[k] || byKey[k].length !== 7 || byKey[k].slice(1).some(v => !v || !String(v).trim())) {
      throw new Error('Missing 6-locale Wave N i18n entry for key ' + k);
    }
  }
  results.i18n6Locales = true;

  // 8. #test-suite >= 75/75 (76 tests) and Wave N tests #72..#76 PASS
  const testIds = [...html.matchAll(/\{\s*id:\s*(\d+)\s*,\s*run:/g)].map(m => Number(m[1]));
  if (testIds.length < 75) throw new Error('Expected >=75 tests in #test-suite, found ' + testIds.length);
  const startIdx = html.indexOf('{ id: 72, run:');
  const endIdx = html.indexOf('\n            ];', startIdx);
  if (startIdx < 0 || endIdx < 0) throw new Error('Could not locate Wave N test definitions 72..76');
  const wnArr = vm.runInContext('[' + html.slice(startIdx, endIdx) + ']', ctx);
  const waveNPass = {};
  for (const t of wnArr) {
    const passed = Boolean(t.run());
    if (!passed) throw new Error('Built-in Web Studio test #' + t.id + ' FAILED');
    waveNPass[t.id] = passed;
  }
  results.suiteCount = testIds.length;
  results.waveNPass = waveNPass;
  console.log(JSON.stringify(results));
})().catch(err => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
"""
        proc = subprocess.run(
            [node_bin, "-e", probe, str(REPO_ROOT / "docs" / "index.html")],
            capture_output=True,
            text=True,
            timeout=45,
        )
        self.assertEqual(proc.returncode, 0, f"Node Web Studio Wave N verification failed:\n{proc.stderr}\n{proc.stdout}")
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(data["wizard"])
        self.assertTrue(data["insertImage"])
        self.assertTrue(data["cipherGate"])
        self.assertTrue(data["shieldScan"])
        self.assertTrue(data["offlineDoctor"])
        self.assertTrue(data["nbSanitize"])
        self.assertTrue(data["i18n6Locales"])
        self.assertGreaterEqual(data["suiteCount"], 75)
        self.assertEqual(data["waveNPass"], {"72": True, "73": True, "74": True, "75": True, "76": True})

    def test_ci_workflow_registers_all_four_wave_n_tests_and_zero_python3(self) -> None:
        ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("python3 ", ci_text, "ci.yml must use Windows-safe `python`, never `python3 `")
        for test_file in (
            "tests/test_waveN_dual_export_hardening.py",
            "tests/test_waveN_security_wal_inputs.py",
            "tests/test_waveN_data_ref_ai_hardening.py",
            "tests/test_waveN_ui_wizards_web.py",
        ):
            self.assertGreaterEqual(
                ci_text.count(test_file),
                2,
                f"{test_file} must be registered in both PySide6 and Anti-SIGABRT CI blocks",
            )
        self.assertIn("uninstaller_gui.py", ci_text)

    def test_zero_phi_accession_tokens_in_all_owned_files(self) -> None:
        owned_files = [
            "installer_gui.py",
            "uninstaller_gui.py",
            "install.sh",
            "docs/install.sh",
            "uninstall.sh",
            "docs/uninstall.sh",
            "install.ps1",
            "docs/install.ps1",
            "uninstall.ps1",
            "docs/uninstall.ps1",
            "multi_writer/ui/suite_tabs_mixin.py",
            "multi_writer/ui/git_collab_panel.py",
            "multi_writer/ui/assistant_pane.py",
            "multi_writer/ui/document_outline.py",
            "multi_writer/ui/qt_compat.py",
            "multi_writer/ui/theme.py",
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_n_wizards_security.js",
            "web_studio/src/wave_n_wizards_security.css",
            "web_studio/src/wave_k_i18n.js",
            "scripts/build_web_studio.py",
            "docs/index.html",
            "index.html",
            ".github/workflows/ci.yml",
        ]
        # Construct forbidden clinical accession prefixes dynamically so the test itself never embeds them literally
        forbidden_re = re.compile(
            r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*",
            re.IGNORECASE,
        )
        hits: List[str] = []
        for rel in owned_files:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="ignore")
            m = forbidden_re.search(text)
            if m:
                hits.append(f"{rel}: {m.group(0)}")
        self.assertEqual(hits, [], f"Forbidden clinical accession tokens found: {hits}")


if __name__ == "__main__":
    unittest.main()
