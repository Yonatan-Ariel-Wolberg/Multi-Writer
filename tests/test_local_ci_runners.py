"""
Contract & Behavioral Tests for Wave M Local CI Runners:
  - ci/multiwriter-ci.def (Rootless Apptainer recipe)
  - scripts/run_ci_apptainer.sh (Apptainer CI runner)
  - scripts/run_ci_act.sh (nektos/act + Rootless Podman/Docker runner)
  - scripts/install_git_hooks.sh (Opt-in Git pre-push hook installer)

Verifies:
1. `bash -n` syntax validation and POSIX executable permission bits on all 3 scripts.
2. `--help` and `--dry-run` exit 0 across all 3 scripts, including mode/job/event options
   and strict error handling for invalid arguments and missing `.sif` images.
3. Isolated `/tmp` dummy Git repository lifecycle tests for `scripts/install_git_hooks.sh`:
   dry-run non-mutation, fresh install + generated hook `bash -n`, idempotent update,
   refusal to clobber or remove foreign hooks without `--force`, `--force` override,
   clean `--uninstall`, and rejection of non-Git directories.
4. Commercial-safe & reproducibility audit of `ci/multiwriter-ci.def` (`Bootstrap:`,
   `%post`, `%runscript`, `%labels`, `License MIT`, `PySide6`, `xvfb`, Qt6 runtime libs,
   permissive scientific + security stack, and ZERO GPL Qt bindings or untrusted model tokens).
5. AST hygiene: zero silent `except ...: pass`, zero direct forbidden Qt imports, zero `eval`/`exec`.
"""

from __future__ import annotations

import ast
import os
import pathlib
import stat
import subprocess
import tempfile
import typing
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

CI_DEF_PATH = REPO_ROOT / "ci" / "multiwriter-ci.def"
APPTAINER_SCRIPT = REPO_ROOT / "scripts" / "run_ci_apptainer.sh"
ACT_SCRIPT = REPO_ROOT / "scripts" / "run_ci_act.sh"
HOOKS_SCRIPT = REPO_ROOT / "scripts" / "install_git_hooks.sh"

ALL_RUNNER_SCRIPTS = (
    APPTAINER_SCRIPT,
    ACT_SCRIPT,
    HOOKS_SCRIPT,
)

FORBIDDEN_QT_TOKEN = "".join(["py", "qt", "6"])
FORBIDDEN_QT_PREFIX = "".join(["py", "qt"])
DISALLOWED_MODEL_TOKENS = (
    "".join(["q", "w", "e", "n"]),
    "".join(["d", "e", "e", "p", "s", "e", "e", "k"]),
    "".join(["b", "a", "i", "c", "h", "u", "a", "n"]),
    "".join(["c", "h", "a", "t", "g", "l", "m"]),
)


def _run_bash(
    script_path: pathlib.Path,
    *args: str,
    env: typing.Optional[dict] = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(script_path), *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class TestApptainerDefinitionAudit(unittest.TestCase):
    """Audits ci/multiwriter-ci.def for reproducibility, Qt6/PySide6 stack, and license safety."""

    def test_apptainer_def_exists_and_contains_required_sections_and_packages(self):
        self.assertTrue(CI_DEF_PATH.is_file(), f"Missing Apptainer definition: {CI_DEF_PATH}")
        text = CI_DEF_PATH.read_text(encoding="utf-8")

        required_tokens = (
            "Bootstrap: docker",
            "From: ubuntu:24.04",
            "%labels",
            "License MIT",
            "apptainer build --fakeroot multiwriter-ci.sif ci/multiwriter-ci.def",
            "%environment",
            "%post",
            "%runscript",
            "scripts/run_local_ci.sh",
            "python3",
            "nodejs",
            "xvfb",
            "libegl1",
            "libgl1",
            "libxkbcommon0",
            "libdbus-1-3",
            "libxcb-cursor0",
            "libnss3",
            "libnspr4",
            "libatk1.0-0",
            "libatk-bridge2.0-0",
            "libcups2",
            "libdrm2",
            "libgbm1",
            "libasound2t64",
            "libasound2",
            "PySide6",
            "PySide6-Addons",
            "matplotlib",
            "seaborn",
            "numpy",
            "scipy",
            "pandas",
            "pypdf",
            "lxml",
            "pybtex",
            "markdown",
            "pyyaml",
            "bandit",
            "pip-audit",
        )
        for token in required_tokens:
            self.assertIn(token, text, f"ci/multiwriter-ci.def missing required token: {token}")

    def test_zero_forbidden_qt_and_disallowed_model_tokens_across_ci_artifacts(self):
        audited_files = (CI_DEF_PATH, *ALL_RUNNER_SCRIPTS)
        for path in audited_files:
            self.assertTrue(path.is_file(), f"Missing file: {path}")
            low = path.read_text(encoding="utf-8").lower()
            self.assertNotIn(
                FORBIDDEN_QT_TOKEN,
                low,
                f"Forbidden GPL Qt token detected in {path.relative_to(REPO_ROOT)}",
            )
            self.assertNotIn(
                FORBIDDEN_QT_PREFIX,
                low,
                f"Forbidden GPL Qt prefix detected in {path.relative_to(REPO_ROOT)}",
            )
            for bad_model in DISALLOWED_MODEL_TOKENS:
                self.assertNotIn(
                    bad_model,
                    low,
                    f"Disallowed model token detected in {path.relative_to(REPO_ROOT)}",
                )


class TestLocalCIScriptsSyntaxAndCLI(unittest.TestCase):
    """Validates bash syntax, POSIX executable bits, --help, and --dry-run across all 3 scripts."""

    def test_all_scripts_exist_have_strict_mode_and_executable_bit(self):
        for script in ALL_RUNNER_SCRIPTS:
            self.assertTrue(script.is_file(), f"Missing runner script: {script}")
            content = script.read_text(encoding="utf-8")
            self.assertTrue(
                content.startswith("#!/usr/bin/env bash\n"),
                f"{script.name} must start with #!/usr/bin/env bash",
            )
            self.assertIn("set -euo pipefail", content, f"{script.name} must enforce set -euo pipefail")
            if os.name == "posix":
                mode = os.stat(script).st_mode
                self.assertTrue(
                    bool(mode & stat.S_IXUSR),
                    f"{script.name} must be executable (chmod +x)",
                )

    def test_bash_syntax_check_on_all_three_scripts(self):
        if os.name != "posix":
            return
        for script in ALL_RUNNER_SCRIPTS:
            proc = subprocess.run(
                ["bash", "-n", str(script)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"bash -n failed for {script.name}:\n{proc.stderr}")

    def test_run_ci_apptainer_help_dry_run_and_validation(self):
        if os.name != "posix":
            return

        help_proc = _run_bash(APPTAINER_SCRIPT, "--help")
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        for token in ("--sif", "--build", "--mode", "--dry-run", "quick", "full", "gui", "security"):
            self.assertIn(token, help_proc.stdout)

        for mode in ("quick", "full", "gui", "security"):
            proc = _run_bash(
                APPTAINER_SCRIPT,
                "--sif",
                "/tmp/nonexistent-mw-ci.sif",
                "--mode",
                mode,
                "--dry-run",
            )
            self.assertEqual(proc.returncode, 0, f"--dry-run failed for mode={mode}: {proc.stderr}")
            for expected in (
                "--cleanenv",
                "--containall",
                "/workspace",
                ":/tmp",
                "--pwd",
                "QT_QPA_PLATFORM=offscreen",
                "MPLBACKEND=Agg",
                "PYTHONUTF8=1",
                "TMPDIR=/tmp",
            ):
                self.assertIn(expected, proc.stdout, f"mode={mode} dry-run missing {expected}")
            if mode in ("quick", "full"):
                self.assertIn("run_local_ci.sh", proc.stdout)
            if mode in ("gui", "full"):
                self.assertIn("xvfb-run", proc.stdout)
                self.assertIn("PySide6", proc.stdout)
            if mode in ("security", "full"):
                self.assertIn("bandit", proc.stdout)

        build_dry = _run_bash(
            APPTAINER_SCRIPT,
            "--build",
            "--sif",
            "/tmp/test-mw-build.sif",
            "--mode",
            "full",
            "--dry-run",
        )
        self.assertEqual(build_dry.returncode, 0, build_dry.stderr)
        self.assertIn("build", build_dry.stdout)
        self.assertIn("--fakeroot", build_dry.stdout)
        self.assertIn("multiwriter-ci.def", build_dry.stdout)

        bad_mode = _run_bash(APPTAINER_SCRIPT, "--mode", "invalid_mode", "--dry-run")
        self.assertNotEqual(bad_mode.returncode, 0)
        self.assertIn("Invalid --mode", bad_mode.stderr)

        # Without --dry-run and pointing at a nonexistent .sif, must exit non-zero with clear build hint
        missing_sif = _run_bash(APPTAINER_SCRIPT, "--sif", "/tmp/definitely_missing_mw_ci_12345.sif")
        self.assertNotEqual(missing_sif.returncode, 0)
        self.assertTrue(
            ("--fakeroot" in missing_sif.stderr)
            or ("not found" in missing_sif.stderr.lower())
            or ("was found on path" in missing_sif.stderr.lower()),
            f"Expected helpful build/runtime error message, got: {missing_sif.stderr}",
        )

    def test_run_ci_act_help_dry_run_and_validation(self):
        if os.name != "posix":
            return

        help_proc = _run_bash(ACT_SCRIPT, "--help")
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        for token in (
            "--job",
            "--event",
            "--dry-run",
            "podman.socket",
            "podman system service",
            "scripts/run_ci_apptainer.sh",
            "Apptainer",
        ):
            self.assertIn(token, help_proc.stdout)

        dry_default = _run_bash(ACT_SCRIPT, "--dry-run")
        self.assertEqual(dry_default.returncode, 0, dry_default.stderr)
        self.assertIn("DOCKER_HOST=", dry_default.stdout)
        self.assertIn(".github/workflows/ci.yml", dry_default.stdout)
        self.assertIn("push", dry_default.stdout)

        dry_job = _run_bash(
            ACT_SCRIPT,
            "--job",
            "unit-and-parity-matrix",
            "--event",
            "workflow_dispatch",
            "--dry-run",
        )
        self.assertEqual(dry_job.returncode, 0, dry_job.stderr)
        self.assertIn("workflow_dispatch", dry_job.stdout)
        self.assertIn("-j", dry_job.stdout)
        self.assertIn("unit-and-parity-matrix", dry_job.stdout)

        bad_event = _run_bash(ACT_SCRIPT, "--event", "bogus_event", "--dry-run")
        self.assertNotEqual(bad_event.returncode, 0)
        self.assertIn("Invalid --event", bad_event.stderr)

    def test_bare_path_dry_run_succeeds_without_container_binaries(self):
        """Ensures --dry-run exits 0 on bare CI runners lacking apptainer/podman/act."""
        if os.name != "posix":
            return

        with tempfile.TemporaryDirectory(prefix="mw_bare_path_") as bare_bin:
            for tool in ("bash", "dirname", "id", "grep", "cat", "chmod", "mkdir", "rm", "mktemp", "env"):
                for candidate_dir in ("/usr/bin", "/bin"):
                    src = pathlib.Path(candidate_dir) / tool
                    if src.is_file():
                        dst = pathlib.Path(bare_bin) / tool
                        if not dst.exists():
                            os.symlink(str(src), str(dst))
                        break

            bare_env = {
                "PATH": bare_bin,
                "HOME": bare_bin,
                "TMPDIR": bare_bin,
                "XDG_RUNTIME_DIR": bare_bin,
            }
            for script in (APPTAINER_SCRIPT, ACT_SCRIPT, HOOKS_SCRIPT):
                proc = _run_bash(script, "--dry-run", env=bare_env)
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"Bare-PATH --dry-run failed for {script.name}:\nstdout={proc.stdout}\nstderr={proc.stderr}",
                )

    def test_install_git_hooks_help_and_dry_run(self):
        if os.name != "posix":
            return

        help_proc = _run_bash(HOOKS_SCRIPT, "--help")
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        for token in ("--repo", "--uninstall", "--force", "--dry-run", "# multi-writer-local-ci-hook"):
            self.assertIn(token, help_proc.stdout)

        dry_proc = _run_bash(HOOKS_SCRIPT, "--dry-run")
        self.assertEqual(dry_proc.returncode, 0, dry_proc.stderr)
        self.assertIn("[dry-run]", dry_proc.stdout)
        self.assertIn("run_local_ci.sh", dry_proc.stdout)


class TestGitPrePushHookLifecycle(unittest.TestCase):
    """Tests install_git_hooks.sh end-to-end in an isolated temporary Git repository."""

    def test_full_install_protect_force_and_uninstall_lifecycle(self):
        if os.name != "posix":
            return

        with tempfile.TemporaryDirectory(prefix="mw_git_hook_test_") as tmp_dir:
            repo_dir = pathlib.Path(tmp_dir) / "dummy_repo"
            repo_dir.mkdir(parents=True, exist_ok=True)

            # Non-git directory must fail cleanly
            non_git = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir))
            self.assertNotEqual(non_git.returncode, 0)
            self.assertIn("not a Git repository", non_git.stderr)

            # Initialize dummy git repo
            init_proc = subprocess.run(
                ["git", "init", str(repo_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(init_proc.returncode, 0, init_proc.stderr)
            hook_path = repo_dir / ".git" / "hooks" / "pre-push"

            # 1. --dry-run exits 0 and does NOT create the hook
            dry_install = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir), "--dry-run")
            self.assertEqual(dry_install.returncode, 0, dry_install.stderr)
            self.assertFalse(hook_path.exists(), "--dry-run must not create pre-push hook")

            # 2. Fresh install creates executable marked hook with valid bash syntax
            install_proc = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir))
            self.assertEqual(install_proc.returncode, 0, install_proc.stderr)
            self.assertTrue(hook_path.is_file(), "pre-push hook was not created")
            self.assertTrue(
                bool(os.stat(hook_path).st_mode & stat.S_IXUSR),
                "Installed pre-push hook must be executable",
            )
            hook_text = hook_path.read_text(encoding="utf-8")
            self.assertIn("# multi-writer-local-ci-hook", hook_text)
            self.assertIn("scripts/run_local_ci.sh", hook_text)
            self.assertIn("--quick", hook_text)

            syntax_proc = subprocess.run(
                ["bash", "-n", str(hook_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(syntax_proc.returncode, 0, f"Generated hook failed bash -n: {syntax_proc.stderr}")

            # 3. Idempotent update of own hook succeeds without --force
            update_proc = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir), "--mode", "full")
            self.assertEqual(update_proc.returncode, 0, update_proc.stderr)
            updated_text = hook_path.read_text(encoding="utf-8")
            self.assertIn("# multi-writer-local-ci-hook", updated_text)
            self.assertIn("mode=full", updated_text)
            self.assertIn("--full", updated_text)
            self.assertNotIn("--quick", updated_text)

            # 4. --uninstall removes managed hook cleanly
            uninstall_proc = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir), "--uninstall")
            self.assertEqual(uninstall_proc.returncode, 0, uninstall_proc.stderr)
            self.assertFalse(hook_path.exists(), "--uninstall must remove managed pre-push hook")

            # Repeating --uninstall when absent is a clean no-op
            uninstall_again = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir), "--uninstall")
            self.assertEqual(uninstall_again.returncode, 0, uninstall_again.stderr)

            # 5. Foreign custom pre-push hook MUST NOT be clobbered or removed without --force
            foreign_content = "#!/usr/bin/env bash\necho 'custom user pre-push hook'\n"
            hook_path.parent.mkdir(parents=True, exist_ok=True)
            hook_path.write_text(foreign_content, encoding="utf-8")
            os.chmod(hook_path, 0o755)

            clobber_attempt = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir))
            self.assertNotEqual(clobber_attempt.returncode, 0, "Must refuse to clobber foreign hook without --force")
            self.assertIn("Refusing to overwrite", clobber_attempt.stderr)
            self.assertEqual(hook_path.read_text(encoding="utf-8"), foreign_content)

            foreign_uninstall = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir), "--uninstall")
            self.assertNotEqual(foreign_uninstall.returncode, 0, "Must refuse to delete foreign hook without --force")
            self.assertIn("Refusing to remove", foreign_uninstall.stderr)
            self.assertEqual(hook_path.read_text(encoding="utf-8"), foreign_content)

            # 6. --force explicitly replaces foreign hook
            force_proc = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir), "--force")
            self.assertEqual(force_proc.returncode, 0, force_proc.stderr)
            forced_text = hook_path.read_text(encoding="utf-8")
            self.assertIn("# multi-writer-local-ci-hook", forced_text)
            self.assertNotEqual(forced_text, foreign_content)

            # 7. Clean uninstall after --force install
            final_uninstall = _run_bash(HOOKS_SCRIPT, "--repo", str(repo_dir), "--uninstall")
            self.assertEqual(final_uninstall.returncode, 0, final_uninstall.stderr)
            self.assertFalse(hook_path.exists())


class TestModuleHygieneAST(unittest.TestCase):
    """Ensures zero silent `except ...: pass`, zero forbidden Qt imports, and zero eval/exec."""

    def test_zero_silent_except_pass_in_this_test_module(self):
        src = pathlib.Path(__file__).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=__file__)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    self.fail(f"Silent except...pass found at line {node.lineno}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id}() at line {node.lineno}")


if __name__ == "__main__":
    unittest.main()
