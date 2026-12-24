"""
Wave C Tests — Packaging, Installers, Supply-Chain Security, Licensing & Honest CI.

Behavioral and contract verification covering:
1. `requirements.lock` PEP 508 Python 3.9–3.12 compatibility & upgraded `scripts/verify_lockfile.py`.
2. `installer_gui.py`: Tkinter `src_dir=` fix, `THIRD_PARTY_NOTICES.md`/`SECURITY.md`/`licenses/`
   installation, `perform_clean_uninstall()` `tex_bundle` + Windows HKCU registry + process cleanup,
   and zero silent `except ...: pass`.
3. `scripts/bundle_offline_ollama.py`: pinned `PINNED_OLLAMA_VERSION` (zero `releases/latest`),
   fail-closed SHA-256 verification against `sha256sum.txt` / pinned checksum map, and
   `--allow-unverified-dev` explicit override.
4. `.github/workflows/build-release.yml`, `.github/workflows/ci.yml`, `.github/dependabot.yml`,
   `build_unix.sh`, `build_macos.sh`, `build_windows.bat`, and `installer/setup.iss`:
   YAML validity, macOS `zip -y -r` + Offline-AI `codesign`, ClamAV `--alert-exceeds-max=yes`
   on uncompressed trees, accurate SPDX 2.3 SBOM, immutable release tag guard, frozen-binary
   launch smoke test, dynamic `markdown.extensions`/`pybtex`/`plotly` PyInstaller bundling,
   expanded Bandit & `requirements.lock` `pip-audit`, and Wave B PySide6 smoke preservation.
5. `install.sh` / `docs/install.sh` & `install.ps1` / `docs/install.ps1`:
   100% byte-identical mirrors, arch safety checks, explicit `--source`/`-FromSource` gates,
   stale `.venv` cleanup on Linux binary install, macOS PATH notice, `$LASTEXITCODE` & `return`.
6. Verbatim `licenses/{LGPL-3.0,GPL-3.0,APACHE-2.0}.txt`, `THIRD_PARTY_NOTICES.md` (incl. KaTeX),
   `SECURITY.md` (`1.4.x`), `docs/DOCUMENTATION_INDEX.md`, `docs/guides/SECURITY_CI_AND_LICENSING.md`,
   and `nextgen/README.md` (zero GPLv2 `BusyTeX-WASM` contradiction).
"""

import ast
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

try:
    import yaml
except ImportError:
    yaml = None

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import installer_gui


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _sha256_file(rel: str) -> str:
    return hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest()


def _load_script(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(REPO_ROOT / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestLockfilePEP508AndVerifier(unittest.TestCase):
    """Tests requirements.lock Python 3.9–3.12 compatibility and scripts/verify_lockfile.py."""

    @classmethod
    def setUpClass(cls):
        cls.verifier = _load_script("verify_lockfile_wavec", "scripts/verify_lockfile.py")

    def test_repo_lockfile_passes_across_python_39_to_312_with_expected_pins(self):
        errors = self.verifier.verify_lockfile(
            REPO_ROOT / "requirements.txt",
            REPO_ROOT / "requirements.lock",
        )
        self.assertEqual(errors, [], f"requirements.lock failed verification: {errors}")

        entries = self.verifier._parse_requirements(REPO_ROOT / "requirements.lock")
        resolved = {}
        for py_ver in ("3.9", "3.10", "3.11", "3.12"):
            active = {}
            for pkg, op, ver, marker, _lineno in entries:
                if self.verifier.evaluate_marker(marker, py_ver):
                    norm = self.verifier._norm_pkg(pkg)
                    self.assertNotIn(norm, active, f"Duplicate pin for {pkg} on Python {py_ver}")
                    self.assertEqual(op, "==")
                    active[norm] = ver
            resolved[py_ver] = active

        # Python 3.9 gets Python-3.9-compatible versions for every package
        self.assertEqual(resolved["3.9"]["pillow"], "11.3.0")
        self.assertEqual(resolved["3.9"]["markdown"], "3.9")
        self.assertEqual(resolved["3.9"]["pypdf"], "6.9.0")
        self.assertEqual(resolved["3.9"]["plotly"], "5.24.1")
        self.assertEqual(resolved["3.9"]["pyside6"], resolved["3.9"]["pyside6-addons"])

        # Python 3.10 avoids >=3.11-only Pillow==13.0.0 & markdown==3.11.4
        self.assertEqual(resolved["3.10"]["pillow"], "11.3.0")
        self.assertEqual(resolved["3.10"]["markdown"], "3.9")
        self.assertEqual(resolved["3.10"]["pypdf"], "7.4.2")
        self.assertEqual(resolved["3.10"]["plotly"], "7.2.0")

        # Python 3.11 & 3.12 get latest patched versions
        for py_ver in ("3.11", "3.12"):
            self.assertEqual(resolved[py_ver]["pillow"], "13.0.0")
            self.assertEqual(resolved[py_ver]["markdown"], "3.11.4")
            self.assertEqual(resolved[py_ver]["pypdf"], "7.4.2")
            self.assertEqual(resolved[py_ver]["plotly"], "7.2.0")
            self.assertEqual(resolved[py_ver]["pyside6"], "6.10.2")

        # macOS (darwin) pins Qt 6.8 LTS (PySide6==6.8.3, macosx_12_0_universal2) for macOS 12+ Intel & ARM64
        for py_ver in ("3.9", "3.10", "3.11", "3.12"):
            darwin_active = {
                self.verifier._norm_pkg(pkg): ver
                for pkg, _op, ver, marker, _ln in entries
                if self.verifier.evaluate_marker(marker, py_ver, sys_platform="darwin")
            }
            self.assertEqual(darwin_active["pyside6"], "6.8.3")
            self.assertEqual(darwin_active["pyside6-addons"], "6.8.3")

    def test_verifier_rejects_unguarded_py311_and_py310_pins_and_marker_gaps(self):
        with tempfile.TemporaryDirectory(prefix="mw_lock_wavec_") as tmp_dir:
            req = pathlib.Path(tmp_dir) / "requirements.txt"
            lock = pathlib.Path(tmp_dir) / "requirements.lock"
            req.write_text(
                "Pillow>=8.0.0\nmarkdown>=3.5.0\npypdf>=3.0.0\nplotly>=5.18.0\n",
                encoding="utf-8",
            )
            # 1. Unguarded >=3.11 and >=3.10 pins must fail for Python 3.9 / 3.10
            lock.write_text(
                "Pillow==13.0.0\nmarkdown==3.11.4\npypdf==7.4.2\nplotly==7.2.0\n",
                encoding="utf-8",
            )
            errs = self.verifier.verify_lockfile(req, lock)
            joined = "\n".join(errs)
            self.assertIn("Pillow==13.0.0", joined)
            self.assertIn("markdown==3.11.4", joined)
            self.assertIn("pypdf==7.4.2", joined)
            self.assertIn("plotly==7.2.0", joined)
            self.assertIn("Python 3.9", joined)
            self.assertIn("Python 3.10", joined)

            # 2. Marker gap (skips Python 3.10) must be caught
            lock.write_text(
                'Pillow==11.3.0 ; python_version < "3.10"\n'
                'Pillow==13.0.0 ; python_version >= "3.11"\n'
                'markdown==3.9 ; python_version < "3.11"\n'
                'markdown==3.11.4 ; python_version >= "3.11"\n'
                'pypdf==6.9.0 ; python_version < "3.10"\n'
                'pypdf==7.4.2 ; python_version >= "3.10"\n'
                'plotly==5.24.1 ; python_version < "3.10"\n'
                'plotly==7.2.0 ; python_version >= "3.10"\n',
                encoding="utf-8",
            )
            gap_errs = self.verifier.verify_lockfile(req, lock)
            self.assertTrue(
                any("Pillow" in e and "Python 3.10" in e for e in gap_errs),
                f"Expected missing Python 3.10 gap error for Pillow, got: {gap_errs}",
            )

            # 3. Overlapping markers on Python 3.10 must be caught
            lock.write_text(
                'Pillow==11.3.0 ; python_version <= "3.10"\n'
                'Pillow==12.0.0 ; python_version >= "3.10"\n'
                "markdown==3.9\npypdf==6.9.0\nplotly==5.24.1\n",
                encoding="utf-8",
            )
            dup_errs = self.verifier.verify_lockfile(req, lock)
            self.assertTrue(
                any("duplicate active lockfile pin" in e and "Python 3.10" in e for e in dup_errs),
                f"Expected duplicate active marker error on Python 3.10, got: {dup_errs}",
            )


class TestInstallerGuiWaveCFixes(unittest.TestCase):
    """Behavioral tests for Tkinter src_dir= fix, license files copy, and clean uninstall upgrades."""

    def test_tk_gui_installer_calls_perform_installation_with_src_dir_kwarg(self):
        """Regression test for P0 crash: tk_gui_installer must pass src_dir=, NOT source_dir=."""
        captured_buttons = {}

        class _FakeVar:
            def __init__(self, value=None):
                self._v = value

            def get(self):
                return self._v

            def set(self, v):
                self._v = v

        class _FakeWidget:
            def __init__(self, *args, **kwargs):
                self._kwargs = kwargs

            def pack(self, *args, **kwargs):
                return self

            def title(self, *args, **kwargs):
                pass

            def geometry(self, *args, **kwargs):
                pass

            def resizable(self, *args, **kwargs):
                pass

            def update_idletasks(self):
                pass

            def destroy(self):
                pass

            def mainloop(self):
                # Simulate user clicking the Install button inside the Tkinter dialog
                captured_buttons["Install"]()

        def _fake_button(*args, **kwargs):
            text = kwargs.get("text")
            if text and "command" in kwargs:
                captured_buttons[text] = kwargs["command"]
            return _FakeWidget(*args, **kwargs)

        fake_tk = types.ModuleType("tkinter")
        fake_tk.Tk = _FakeWidget
        fake_tk.Frame = _FakeWidget
        fake_tk.Label = _FakeWidget
        fake_tk.Entry = _FakeWidget
        fake_tk.Checkbutton = _FakeWidget
        fake_tk.Button = _fake_button
        fake_tk.StringVar = _FakeVar
        fake_tk.BooleanVar = _FakeVar

        fake_fd = types.ModuleType("tkinter.filedialog")
        fake_fd.askdirectory = lambda **kw: ""
        fake_mb = types.ModuleType("tkinter.messagebox")
        shown_info = []
        shown_errors = []
        fake_mb.showinfo = lambda title, msg: shown_info.append((title, msg))
        fake_mb.showerror = lambda title, msg: shown_errors.append((title, msg))
        fake_tk.filedialog = fake_fd
        fake_tk.messagebox = fake_mb

        with tempfile.TemporaryDirectory(prefix="mw_tk_inst_") as tmp_dir:
            target_dir = os.path.join(tmp_dir, "installed")
            called_kwargs = {}

            def _spy_install(**kwargs):
                called_kwargs.update(kwargs)
                # Invoke real signature binding check so any wrong kwarg raises TypeError!
                import inspect
                inspect.signature(installer_gui.perform_installation).bind(**kwargs)

            with mock.patch.dict(
                sys.modules,
                {"tkinter": fake_tk, "tkinter.filedialog": fake_fd, "tkinter.messagebox": fake_mb},
            ), mock.patch.object(installer_gui, "get_default_install_dir", return_value=target_dir), \
                 mock.patch.object(installer_gui, "perform_installation", side_effect=_spy_install):
                rc = installer_gui.tk_gui_installer(setup_venv=False)

        self.assertEqual(rc, 0, f"tk_gui_installer failed with errors: {shown_errors}")
        self.assertEqual(shown_errors, [])
        self.assertEqual(len(shown_info), 1)
        self.assertIn("src_dir", called_kwargs)
        self.assertNotIn("source_dir", called_kwargs)
        self.assertEqual(called_kwargs["target_dir"], target_dir)

    def test_install_files_includes_notices_security_and_licenses_dir_and_copies_them(self):
        for required in ("THIRD_PARTY_NOTICES.md", "SECURITY.md", "licenses"):
            self.assertIn(required, installer_gui.INSTALL_FILES)

        with tempfile.TemporaryDirectory(prefix="mw_inst_lic_") as tmp_dir:
            src_dir = os.path.join(tmp_dir, "src")
            dst_dir = os.path.join(tmp_dir, "dst")
            os.makedirs(os.path.join(src_dir, "multi_writer"), exist_ok=True)
            os.makedirs(os.path.join(src_dir, "multiwriter"), exist_ok=True)
            os.makedirs(os.path.join(src_dir, "licenses"), exist_ok=True)
            for rel in (
                "run.py",
                "LICENSE",
                "THIRD_PARTY_NOTICES.md",
                "SECURITY.md",
                "licenses/LGPL-3.0.txt",
                "licenses/GPL-3.0.txt",
                "licenses/APACHE-2.0.txt",
            ):
                p = os.path.join(src_dir, rel)
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(f"stub {rel}\n")

            installer_gui.perform_installation(
                src_dir=src_dir,
                target_dir=dst_dir,
                create_desktop=False,
                create_menu=False,
                setup_venv=False,
            )
            self.assertTrue(os.path.isfile(os.path.join(dst_dir, "THIRD_PARTY_NOTICES.md")))
            self.assertTrue(os.path.isfile(os.path.join(dst_dir, "SECURITY.md")))
            self.assertTrue(os.path.isfile(os.path.join(dst_dir, "licenses", "LGPL-3.0.txt")))
            self.assertTrue(os.path.isfile(os.path.join(dst_dir, "licenses", "GPL-3.0.txt")))
            self.assertTrue(os.path.isfile(os.path.join(dst_dir, "licenses", "APACHE-2.0.txt")))

    def test_perform_clean_uninstall_removes_tex_bundle_stops_processes_and_cleans_hkcu(self):
        with tempfile.TemporaryDirectory(prefix="mw_unins_wavec_") as tmp_dir:
            fake_home = os.path.join(tmp_dir, "home")
            fake_appdata = os.path.join(tmp_dir, "AppData", "Roaming")
            fake_localappdata = os.path.join(tmp_dir, "AppData", "Local")
            install_dir = os.path.join(fake_localappdata, "Programs", "Multi-Writer")

            tex_targets = [
                os.path.join(fake_home, ".local", "share", "multi-writer", "tex_bundle", "tectonic"),
                os.path.join(fake_home, "Library", "Application Support", "Multi-Writer", "tex_bundle", "typst"),
                os.path.join(fake_localappdata, "Multi-Writer", "tex_bundle", "tectonic.exe"),
                os.path.join(fake_localappdata, "Programs", "Multi-Writer", "tex_bundle", "typst.exe"),
            ]
            for path in tex_targets:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("bin")

            # Simulate POSIX process table with Multi-Writer, bundled ollama, and unrelated processes
            fake_ps_output = (
                f"{os.getpid()} python3 installer_gui.py --uninstall\n"
                "99901 /home/user/.local/share/multi-writer/Multi-Writer\n"
                "99902 /home/user/.local/share/multi-writer/ollama_bundle/bin/ollama serve\n"
                "99903 /usr/bin/bash\n"
            )
            killed = []

            def _fake_kill(pid, sig):
                killed.append((pid, sig))

            # Mock Windows reg.exe cleanup path via _clean_windows_hkcu_registry_keys
            reg_calls = []

            def _fake_subproc_run(cmd, *args, **kwargs):
                if cmd and os.path.basename(cmd[0]).startswith("ps"):
                    return subprocess.CompletedProcess(cmd, 0, stdout=fake_ps_output, stderr="")
                if cmd and os.path.basename(cmd[0]).lower().startswith("reg"):
                    reg_calls.append(cmd)
                    return subprocess.CompletedProcess(cmd, 0, stdout="deleted", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch.object(installer_gui.shutil, "which", side_effect=lambda x: f"/usr/bin/{x}"), \
                 mock.patch.object(installer_gui.subprocess, "run", side_effect=_fake_subproc_run), \
                 mock.patch.object(installer_gui.os, "kill", side_effect=_fake_kill), \
                 mock.patch.object(installer_gui.platform, "system", return_value="Linux"):
                report = installer_gui.perform_clean_uninstall(
                    install_dir,
                    remove_caches=True,
                    purge_user_data=False,
                    home_dir=fake_home,
                    appdata_dir=fake_appdata,
                    localappdata_dir=fake_localappdata,
                    stop_processes=True,
                    clean_registry=False,
                )

            self.assertEqual(report["errors"], [])
            for path in tex_targets:
                self.assertFalse(os.path.exists(path), f"Expected tex_bundle cleaned: {path}")
            self.assertEqual(report["stopped_pids"], [99901, 99902])
            self.assertEqual(killed, [(99901, signal.SIGTERM), (99902, signal.SIGTERM)])

            # Verify Windows HKCU uninstall & QSettings key deletion behavior (force reg.exe fallback so real HKCU is untouched on Windows)
            with mock.patch.dict(sys.modules, {"winreg": None}), \
                 mock.patch.object(installer_gui.platform, "system", return_value="Windows"), \
                 mock.patch.object(installer_gui.shutil, "which", side_effect=lambda x: "reg.exe" if "reg" in x else None), \
                 mock.patch.object(installer_gui.subprocess, "run", side_effect=_fake_subproc_run):
                removed_keys = installer_gui._clean_windows_hkcu_registry_keys(system_name="Windows")

            self.assertIn(r"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Multi-Writer", removed_keys)
            self.assertIn(r"HKCU\Software\MultiWriterStudio", removed_keys)
            self.assertTrue(any("Uninstall\\Multi-Writer" in " ".join(c) for c in reg_calls))


class TestPinnedAndVerifiedOfflineOllamaBundler(unittest.TestCase):
    """Behavioral tests for pinned Ollama release and fail-closed SHA-256 verification."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_script("bundle_offline_ollama_wavec", "scripts/bundle_offline_ollama.py")

    def test_pinned_version_and_no_floating_latest_urls(self):
        src = _read("scripts/bundle_offline_ollama.py")
        self.assertNotIn("releases/latest", src)
        self.assertRegex(self.mod.PINNED_OLLAMA_VERSION, r"^v\d+\.\d+\.\d+")
        self.assertEqual(self.mod.validate_ollama_version_tag(self.mod.PINNED_OLLAMA_VERSION), self.mod.PINNED_OLLAMA_VERSION)

        with self.assertRaises(ValueError):
            self.mod.validate_ollama_version_tag("latest")
        with self.assertRaises(ValueError):
            self.mod.validate_ollama_version_tag("")

        plan = self.mod.build_dry_run_plan("/tmp/mw_dry_test", "smollm2:1.7b", "linux", True)
        self.assertEqual(plan["pinned_ollama_version"], self.mod.PINNED_OLLAMA_VERSION)
        self.assertIn(self.mod.PINNED_OLLAMA_VERSION, plan["release_api_url"])
        self.assertIn(self.mod.PINNED_OLLAMA_VERSION, plan["sha256sum_url"])
        self.assertTrue(plan["sha256_verification_required"])
        self.assertFalse(plan["allow_unverified_dev"])
        for url in plan["fallback_urls"]:
            self.assertNotIn("latest", url)
            self.assertIn(self.mod.PINNED_OLLAMA_VERSION, url)

    def test_sha256_verification_fail_closed_and_dev_override(self):
        with tempfile.TemporaryDirectory(prefix="mw_ollama_sha_") as tmp_dir:
            archive = os.path.join(tmp_dir, "ollama-linux-amd64.tgz")
            with open(archive, "wb") as fh:
                fh.write(b"fake-ollama-payload-v0.6.5")
            good_sha = hashlib.sha256(b"fake-ollama-payload-v0.6.5").hexdigest()
            bad_sha = "f" * 64

            manifest_txt = (
                f"{good_sha}  ./ollama-linux-amd64.tgz\n"
                f"{bad_sha} *ollama-windows-amd64.zip\n"
            )
            parsed = self.mod.parse_sha256sum_manifest(manifest_txt)
            self.assertEqual(parsed["ollama-linux-amd64.tgz"], good_sha)
            self.assertEqual(parsed["ollama-windows-amd64.zip"], bad_sha)

            # 1. Valid manifest entry passes
            res = self.mod.verify_downloaded_archive_sha256(
                archive,
                "ollama-linux-amd64.tgz",
                self.mod.PINNED_OLLAMA_VERSION,
                manifest_map=parsed,
            )
            self.assertTrue(res["verified"])
            self.assertEqual(res["actual_sha256"], good_sha)

            # 2. Tampered digest fails closed
            with self.assertRaises(ValueError) as ctx:
                self.mod.verify_downloaded_archive_sha256(
                    archive,
                    "ollama-linux-amd64.tgz",
                    self.mod.PINNED_OLLAMA_VERSION,
                    manifest_map={"ollama-linux-amd64.tgz": bad_sha},
                )
            self.assertIn("mismatch", str(ctx.exception).lower())

            # 3. Missing asset entry fails closed
            with self.assertRaises(ValueError) as ctx2:
                self.mod.verify_downloaded_archive_sha256(
                    archive,
                    "ollama-linux-amd64.tgz",
                    self.mod.PINNED_OLLAMA_VERSION,
                    manifest_map={"other-asset.tgz": good_sha},
                )
            self.assertIn("fail-closed", str(ctx2.exception).lower())

            # 4. Unreachable remote sha256sum.txt fails closed
            with mock.patch.object(self.mod, "fetch_release_sha256_manifest", side_effect=OSError("offline")):
                with self.assertRaises(ValueError):
                    self.mod.verify_downloaded_archive_sha256(
                        archive,
                        "ollama-linux-amd64.tgz",
                        self.mod.PINNED_OLLAMA_VERSION,
                    )

            # 5. Explicit --allow-unverified-dev bypasses failure with verified=False
            dev_res = self.mod.verify_downloaded_archive_sha256(
                archive,
                "ollama-linux-amd64.tgz",
                self.mod.PINNED_OLLAMA_VERSION,
                allow_unverified_dev=True,
            )
            self.assertFalse(dev_res["verified"])
            self.assertEqual(dev_res["source"], "allow_unverified_dev")


class TestWorkflowsInstallersLicensesAndDocsWaveC(unittest.TestCase):
    """Validates Wave C workflow hardening, installer arch/source guards, license texts, and docs."""

    def test_zero_silent_except_pass_in_modified_python_scripts(self):
        for rel in ("installer_gui.py", "scripts/verify_lockfile.py", "scripts/bundle_offline_ollama.py"):
            tree = ast.parse(_read(rel), filename=rel)
            silent_lines = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        silent_lines.append(node.lineno)
            self.assertEqual(silent_lines, [], f"Silent `except: pass` found in {rel} at lines {silent_lines}")

    def test_yaml_validity_and_dependabot_config(self):
        dep_text = _read(".github/dependabot.yml")
        self.assertIn("version: 2", dep_text)
        self.assertIn('package-ecosystem: "pip"', dep_text)
        self.assertIn('package-ecosystem: "github-actions"', dep_text)
        self.assertIn('interval: "weekly"', dep_text)

        if yaml is not None:
            for rel in (
                ".github/workflows/build-release.yml",
                ".github/workflows/ci.yml",
                ".github/dependabot.yml",
            ):
                parsed = yaml.safe_load(_read(rel))
                self.assertIsInstance(parsed, dict, f"Invalid YAML in {rel}")

            dep = yaml.safe_load(dep_text)
            self.assertEqual(dep.get("version"), 2)
            ecosystems = {u["package-ecosystem"]: u["schedule"]["interval"] for u in dep.get("updates", [])}
            self.assertEqual(ecosystems.get("pip"), "weekly")
            self.assertEqual(ecosystems.get("github-actions"), "weekly")

    def test_build_release_hardening_invariants(self):
        wf = _read(".github/workflows/build-release.yml")

        # 1. macOS Lean zip preserves symlinks (-y) via env-hardened ARTIFACT_NAME AND Offline-AI re-signs .app ad-hoc
        self.assertIn("ARTIFACT_NAME: ${{ matrix.artifact_name }}", wf)
        self.assertIn('zip -y -r "../${ARTIFACT_NAME}.zip"', wf)
        self.assertIn("codesign --force --deep --sign - dist/offline_stage/Multi-Writer.app", wf)
        self.assertIn("codesign --verify --deep --strict dist/offline_stage/Multi-Writer.app", wf)

        # 2. EVERY clamscan invocation enforces --alert-exceeds-max=yes and 4000M limits
        clam_lines = [ln.strip() for ln in wf.splitlines() if ln.strip().startswith("clamscan ")]
        self.assertGreaterEqual(len(clam_lines), 4, "Expected staging + archive + cross-platform clamscan gates")
        for ln in clam_lines:
            self.assertIn("--alert-exceeds-max=yes", ln, f"clamscan missing --alert-exceeds-max=yes: {ln}")
            self.assertIn("--max-filesize=4000M", ln, f"clamscan missing 4000M filesize cap: {ln}")
            self.assertIn("--max-scansize=4000M", ln, f"clamscan missing 4000M scansize cap: {ln}")
        # Never blindly swallow freshclam failure without verifying a valid DB exists
        self.assertNotIn("sudo freshclam || true", wf)
        self.assertIn("/var/lib/clamav/*.cvd", wf)

        # 3. SPDX 2.3 SBOM uses real versions & valid relationship direction
        self.assertNotIn('"versionInfo": "6.6+"', wf)
        self.assertNotIn('"versionInfo": "portable-cpu-eco"', wf)
        self.assertIn('importlib.metadata.version("PySide6")', wf)
        self.assertIn("PINNED_OLLAMA_VERSION", wf)
        self.assertIn('"spdxElementId": aid', wf)
        self.assertIn('"relatedSpdxElement": "SPDXRef-Package-Multi-Writer"', wf)

        # 4. Immutable release tag guard (no blind --clobber on existing published tag)
        self.assertIn("allow_overwrite_prerelease", wf)
        self.assertIn("Refusing to overwrite an immutable published release", wf)

        # 5. Frozen binary launch smoke test + LICENSE & licenses/ bundled
        self.assertIn("Frozen Binary Launch Smoke Test", wf)
        self.assertIn("licenses/LGPL-3.0.txt", wf)
        self.assertIn("licenses/GPL-3.0.txt", wf)
        self.assertIn("licenses/APACHE-2.0.txt", wf)

        # 6. Dynamic hidden imports/data in Windows PyInstaller step & all 3 build scripts
        for rel in (".github/workflows/build-release.yml", "build_unix.sh", "build_macos.sh", "build_windows.bat"):
            txt = _read(rel)
            for flag in (
                "--hidden-import markdown.extensions",
                "--hidden-import pybtex",
                "--collect-data pybtex",
                "--hidden-import plotly",
                "--collect-data plotly",
                "LICENSE",
                "SECURITY.md",
                "licenses",
            ):
                self.assertIn(flag, txt, f"{rel} missing {flag}")

        win_bat = _read("build_windows.bat")
        self.assertIn('if exist "build" rmdir /s /q "build"', win_bat)
        self.assertIn('if exist "dist" rmdir /s /q "dist"', win_bat)

        iss = _read("installer/setup.iss")
        self.assertIn(r'Source: "..\SECURITY.md"; DestDir: "{app}"', iss)
        self.assertIn(r'Source: "..\licenses\*"; DestDir: "{app}\licenses"', iss)

    def test_ci_workflow_expanded_bandit_lockfile_audit_and_waveB_preservation(self):
        ci = _read(".github/workflows/ci.yml")
        self.assertIn("bandit -r multi_writer multiwriter scripts installer_gui.py -lll -ii -s B324", ci)
        self.assertIn("bandit -r scripts installer_gui.py -ll -ii -s B310", ci)
        self.assertIn("pip-audit -r requirements.lock", ci)
        self.assertIn('for must_audit in ("pyside6", "pyside6-addons", "plotly"):', ci)
        # Preserve ALL Wave B pyside6-gui-smoke additions intact
        for wave_b_tok in (
            "tests/test_waveB_widgets_and_theme.py",
            "tests/test_waveB_shell_wiring_and_dialogs.py",
            "Run Standalone Per-File PySide6 Isolation Smoke (Anti-SIGABRT Gate)",
            "tests/test_waveC_ops_packaging_and_security.py",
        ):
            self.assertIn(wave_b_tok, ci, f"ci.yml missing {wave_b_tok}")

    def test_install_sh_and_install_ps1_guards_and_mirror_parity(self):
        self.assertEqual(_sha256_file("install.sh"), _sha256_file("docs/install.sh"))
        self.assertEqual(_sha256_file("install.ps1"), _sha256_file("docs/install.ps1"))

        sh = _read("install.sh")
        self.assertIn("--source", sh)
        self.assertIn("check_binary_arch_compat", sh)
        self.assertIn("clean_stale_linux_install_dir", sh)
        self.assertIn("warn_if_local_bin_not_in_path", sh)
        self.assertIn("Refusing automatic unverified git clone fallback", sh)

        ps1 = _read("install.ps1")
        self.assertIn("[switch]$FromSource", ps1)
        self.assertIn("Assert-NativeSuccess", ps1)
        self.assertIn("$LASTEXITCODE -ne 0", ps1)
        self.assertIn("Refusing automatic unverified git clone fallback", ps1)
        self.assertNotRegex(ps1, r"(?m)^\s*exit\s+1\b", "install.ps1 must use `return` (not `exit 1`) under irm | iex")

        if os.name == "posix":
            # Behavioral tests of extracted bash helpers from install.sh
            for script_rel in ("install.sh", "docs/install.sh", "build_unix.sh", "build_macos.sh"):
                proc = subprocess.run(["bash", "-n", str(REPO_ROOT / script_rel)], capture_output=True, text=True, check=False)
                self.assertEqual(proc.returncode, 0, f"bash -n failed on {script_rel}: {proc.stderr}")

            fn_arch = re.search(r"check_binary_arch_compat\(\)\s*\{[\s\S]*?\n\}", sh).group(0)
            fn_clean = re.search(r"clean_stale_linux_install_dir\(\)\s*\{[\s\S]*?\n\}", sh).group(0)
            fn_path = re.search(r"warn_if_local_bin_not_in_path\(\)\s*\{[\s\S]*?\n\}", sh).group(0)

            def _run_bash(snippet: str, env=None):
                script = "set -euo pipefail\nRED='' GREEN='' YELLOW='' CYAN='' NC=''\n" + snippet
                return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=False)

            # Both Apple Silicon (arm64) and Intel (x86_64) macOS are supported by prebuilt binaries;
            # unsupported Darwin arches (e.g. ppc64) and Linux ARM64 aarch64 MUST be refused fail-closed.
            r_mac_x64 = _run_bash(f"{fn_arch}\ncheck_binary_arch_compat Darwin x86_64")
            self.assertEqual(r_mac_x64.returncode, 0)

            r_mac_arm = _run_bash(f"{fn_arch}\ncheck_binary_arch_compat Darwin arm64")
            self.assertEqual(r_mac_arm.returncode, 0)

            r_mac_ppc = _run_bash(f"{fn_arch}\ncheck_binary_arch_compat Darwin ppc64")
            self.assertNotEqual(r_mac_ppc.returncode, 0)
            self.assertIn("--source", r_mac_ppc.stderr)

            r_lin_arm = _run_bash(f"{fn_arch}\ncheck_binary_arch_compat Linux aarch64")
            self.assertNotEqual(r_lin_arm.returncode, 0)
            self.assertIn("--source", r_lin_arm.stderr)

            r_lin_x64 = _run_bash(f"{fn_arch}\ncheck_binary_arch_compat Linux x86_64")
            self.assertEqual(r_lin_x64.returncode, 0)

            # Linux stale .venv/source cleanup removes stale files while preserving Projects/
            with tempfile.TemporaryDirectory(prefix="mw_stale_clean_") as tmp_dir:
                os.makedirs(os.path.join(tmp_dir, ".venv", "bin"), exist_ok=True)
                os.makedirs(os.path.join(tmp_dir, "multi_writer"), exist_ok=True)
                os.makedirs(os.path.join(tmp_dir, "Projects", "Thesis"), exist_ok=True)
                pathlib.Path(tmp_dir, "run.py").write_text("# stale", encoding="utf-8")
                pathlib.Path(tmp_dir, "Projects", "Thesis", "project.json").write_text("{}", encoding="utf-8")

                r_clean = _run_bash(f"{fn_clean}\nclean_stale_linux_install_dir {tmp_dir!r}")
                self.assertEqual(r_clean.returncode, 0, r_clean.stderr)
                self.assertFalse(os.path.exists(os.path.join(tmp_dir, ".venv")))
                self.assertFalse(os.path.exists(os.path.join(tmp_dir, "multi_writer")))
                self.assertFalse(os.path.exists(os.path.join(tmp_dir, "run.py")))
                self.assertTrue(os.path.isfile(os.path.join(tmp_dir, "Projects", "Thesis", "project.json")))

            # PATH warning triggers when ~/.local/bin is absent from PATH
            r_path = _run_bash(f"HOME='/tmp/fake_mac_home'\nPATH='/usr/bin:/bin'\n{fn_path}\nwarn_if_local_bin_not_in_path")
            self.assertEqual(r_path.returncode, 0)
            self.assertIn("~/.zshrc", r_path.stdout)

    def test_verbatim_license_texts_and_docs_hygiene(self):
        lgpl = _read("licenses/LGPL-3.0.txt")
        gpl = _read("licenses/GPL-3.0.txt")
        apache = _read("licenses/APACHE-2.0.txt")
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", lgpl)
        self.assertIn("Version 3, 29 June 2007", lgpl)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", gpl)
        self.assertIn("Version 3, 29 June 2007", gpl)
        self.assertGreater(len(gpl), 30000)
        self.assertIn("Apache License", apache)
        self.assertIn("Version 2.0, January 2004", apache)
        self.assertGreater(len(apache), 10000)

        notices = _read("THIRD_PARTY_NOTICES.md")
        for tok in ("licenses/LGPL-3.0.txt", "licenses/GPL-3.0.txt", "licenses/APACHE-2.0.txt", "KaTeX", "MIT License"):
            self.assertIn(tok, notices)

        sec = _read("SECURITY.md")
        self.assertIn("**1.4.x**", sec)
        self.assertNotIn("**1.3.x**", sec)
        self.assertIn(".github/dependabot.yml", sec)

        for doc_rel in ("docs/DOCUMENTATION_INDEX.md", "docs/guides/SECURITY_CI_AND_LICENSING.md"):
            txt = _read(doc_rel)
            self.assertIn("v1.4.0", txt, doc_rel)
            self.assertNotIn("v1.3.0", txt, f"Stale v1.3.0 found in {doc_rel}")

        nextgen_readme = _read("nextgen/README.md")
        self.assertNotIn("BusyTeX", nextgen_readme, "GPLv2 BusyTeX-WASM contradicts nextgen ZERO-GPL policy")
        self.assertIn("Typst", nextgen_readme)
        self.assertIn("Apache-2.0", nextgen_readme)


if __name__ == "__main__":
    unittest.main()
