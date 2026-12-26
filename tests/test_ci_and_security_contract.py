"""
CI, Software Supply-Chain Security, Release Immutability & Fail-Closed Installer Contract Tests.

Verifies:
1. `.github/workflows/ci.yml` and `.github/workflows/build-release.yml` YAML validity,
   strict least-privilege `permissions: contents: read`, and ZERO `actions/upload-artifact`.
2. CI matrix coverage (Linux/Windows/macOS x Python 3.10/3.12), LGPLv3 `PySide6` GUI smoke,
   computational performance telemetry summary, Bandit SAST, `pip-audit`, and secret scan.
3. Hardened release controls: `zstd`, ClamAV (`clamscan`) malware gate, SLSA Build Provenance
   (`actions/attest-build-provenance@v4`), SPDX 2.3 SBOM (`Multi-Writer-sbom.spdx.json`),
   and bundled `THIRD_PARTY_NOTICES.md` + `SECURITY.md`.
4. `SECURITY.md` & `.github/CODEOWNERS` completeness.
5. Fail-closed `SHA256SUMS.txt` verification in `install.ps1` and `install.sh` (including
   live isolated subshell behavioral tests of `install.sh`'s `verify_checksum`) and 5/5
   root <-> `docs/` SHA-256 mirror parity.
6. `README.md`, `docs/index.html`, and `index.html` security/verification documentation parity.
"""

import hashlib
import os
import re
import stat
import subprocess
import tempfile
import unittest

try:
    import yaml
except ImportError:
    yaml = None

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _read(rel_path: str) -> str:
    with open(os.path.join(REPO_ROOT, rel_path), "r", encoding="utf-8") as fh:
        return fh.read()


def _sha256_file(rel_path: str) -> str:
    h = hashlib.sha256()
    with open(os.path.join(REPO_ROOT, rel_path), "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class TestWorkflowSecurityAndCIContract(unittest.TestCase):
    """Validates .github/workflows/ci.yml and build-release.yml structure & security invariants."""

    def test_workflows_parse_as_valid_yaml_and_have_zero_upload_artifact(self):
        wf_dir = os.path.join(REPO_ROOT, ".github", "workflows")
        wf_files = sorted(f for f in os.listdir(wf_dir) if f.endswith((".yml", ".yaml")))
        self.assertIn("ci.yml", wf_files)
        self.assertIn("build-release.yml", wf_files)
        self.assertIn("codeql.yml", wf_files)

        for fname in wf_files:
            rel = os.path.join(".github", "workflows", fname)
            text = _read(rel)
            self.assertNotIn(
                "actions/upload-artifact",
                text,
                f"Forbidden actions/upload-artifact found in {rel} (quota exhaustion risk)",
            )
            for deprecated_action in (
                "actions/checkout@v4",
                "actions/checkout@v6",
                "actions/setup-python@v5",
                "actions/setup-python@v6",
                "actions/setup-node@v4",
                "actions/setup-node@v6",
                "actions/attest-build-provenance@v2",
            ):
                self.assertNotIn(
                    deprecated_action,
                    text,
                    f"Deprecated Node 20 action {deprecated_action} found in {rel}; use Node 24 major version",
                )
            if yaml is not None:
                parsed = yaml.safe_load(text)
                self.assertIsInstance(parsed, dict, f"Invalid YAML root in {rel}")
                self.assertIn("jobs", parsed, f"Missing jobs in {rel}")
                self.assertEqual(
                    parsed.get("permissions"),
                    {"contents": "read"},
                    f"{rel} must enforce strict top-level permissions: contents: read",
                )
                # Every step with a bash heredoc on a Windows-capable job MUST explicitly set shell: bash
                for jname, jdef in parsed["jobs"].items():
                    runs_on = str(jdef.get("runs-on", ""))
                    mat_os = str((jdef.get("strategy") or {}).get("matrix", {}).get("os", ""))
                    may_run_windows = ("windows" in runs_on.lower()) or ("windows" in mat_os.lower())
                    if not may_run_windows:
                        continue
                    for step in jdef.get("steps", []):
                        run_cmd = str(step.get("run", ""))
                        if "<<'PYEOF'" in run_cmd or "<<'EOF'" in run_cmd:
                            self.assertEqual(
                                step.get("shell"),
                                "bash",
                                f"{rel} job {jname} step '{step.get('name')}' uses bash heredoc on Windows without shell: bash",
                            )

    def test_ci_workflow_four_jobs_and_least_privilege(self):
        ci_text = _read(".github/workflows/ci.yml")
        self.assertNotIn("contents: write", ci_text, "ci.yml must never request contents: write")
        self.assertNotIn("write-all", ci_text)

        if yaml is not None:
            ci = yaml.safe_load(ci_text)
            # PyYAML maps `on:` to boolean True in YAML 1.1; support both
            triggers = ci.get("on", ci.get(True, {}))
            self.assertIn("push", triggers)
            self.assertIn("pull_request", triggers)
            self.assertIn("workflow_dispatch", triggers)

            jobs = ci["jobs"]
            for required_job in (
                "unit-and-parity-matrix",
                "pyside6-gui-smoke",
                "performance-and-memory-gate",
                "security-sast-and-audit",
            ):
                self.assertIn(required_job, jobs, f"ci.yml missing required job: {required_job}")

            matrix = jobs["unit-and-parity-matrix"]["strategy"]["matrix"]
            self.assertEqual(set(matrix["os"]), {"ubuntu-latest", "windows-latest", "macos-latest"})
            self.assertIn("3.10", [str(v) for v in matrix["python-version"]])
            self.assertIn("3.12", [str(v) for v in matrix["python-version"]])

        for token in (
            'PYTHONUTF8: "1"',
            "py_compile",
            "python -m unittest discover -s tests -v",
            "node --check",
            "bash -n",
            "THIRD_PARTY_NOTICES.md",
            "smollm2:1.7b",
            "xvfb-run",
            "libegl1",
            "libgl1",
            "libxkbcommon0",
            "QT_QPA_PLATFORM: offscreen",
            "MultiWriterApp",
            "tests/test_computational_performance.py",
            "scripts/benchmark_denet.py --quick --markdown-summary",
            "GITHUB_STEP_SUMMARY",
            "bandit",
            "pip-audit",
            "tests/test_ci_and_security_contract.py",
        ):
            self.assertIn(token, ci_text, f"ci.yml missing required token: {token}")

    def test_build_release_workflow_hardening_clamav_slsa_sbom(self):
        rel_text = _read(".github/workflows/build-release.yml")
        if yaml is not None:
            wf = yaml.safe_load(rel_text)
            self.assertEqual(wf.get("permissions"), {"contents": "read"})
            jobs = wf["jobs"]
            self.assertIn("build", jobs)
            self.assertIn("publish-checksums", jobs)
            # Test job must NOT request write permissions
            self.assertNotIn("permissions", jobs["test"])
            # Build & publish-checksums must request id-token + attestations + contents write
            for jname in ("build", "publish-checksums"):
                perms = jobs[jname].get("permissions", {})
                self.assertEqual(perms.get("contents"), "write", f"{jname} missing contents: write")
                self.assertEqual(perms.get("id-token"), "write", f"{jname} missing id-token: write")
                self.assertEqual(perms.get("attestations"), "write", f"{jname} missing attestations: write")

        for token in (
            "zstd",
            "clamav",
            "freshclam",
            "clamscan",
            "--alert-exceeds-max=yes",
            "allow_overwrite_prerelease",
            "actions/attest-build-provenance@v4",
            "subject-path:",
            "Multi-Writer-sbom.spdx.json",
            "SPDX-2.3",
            "THIRD_PARTY_NOTICES.md",
            "SECURITY.md",
            "gh release upload",
            "smollm2:1.7b",
            "--exclude-module PyQt6",
        ):
            self.assertIn(token, rel_text, f"build-release.yml missing supply-chain token: {token}")


class TestSecurityPolicyAndCodeowners(unittest.TestCase):
    """Validates SECURITY.md and .github/CODEOWNERS governance controls."""

    def test_codeowners_protects_critical_paths(self):
        content = _read(".github/CODEOWNERS")
        for expected_pattern in (
            "*",
            "/.github/workflows/",
            "/installer/",
            "/scripts/",
            "/multi_writer/ai/",
            "/SECURITY.md",
            "/THIRD_PARTY_NOTICES.md",
        ):
            found = any(
                line.strip().startswith(expected_pattern) and "@Yonatan-Ariel-Wolberg" in line
                for line in content.splitlines()
                if line.strip() and not line.strip().startswith("#")
            )
            self.assertTrue(found, f".github/CODEOWNERS must protect {expected_pattern} with @Yonatan-Ariel-Wolberg")

    def test_security_md_complete_verification_and_immutability_guide(self):
        sec = _read("SECURITY.md")
        for required in (
            "127.0.0.1",
            "HTTP_PROXY",
            "0 B",
            "MIT",
            "LGPLv3",
            "PySide6",
            "Apache-2.0",
            "smollm2:1.7b",
            "Get-FileHash",
            "sha256sum",
            "SHA256SUMS.txt",
            "gh attestation verify",
            "Yonatan-Ariel-Wolberg/Multi-Writer",
            "Multi-Writer-sbom.spdx.json",
            "clamscan",
            "Immutable Releases",
            "Signed Commits",
            "Dependabot",
            "Push Protection",
            "-SkipChecksum",
            "--skip-checksum",
        ):
            self.assertIn(required, sec, f"SECURITY.md missing required section/token: {required}")


class TestFailClosedInstallersAndMirrors(unittest.TestCase):
    """Verifies fail-closed SHA256SUMS.txt verification in install.ps1/install.sh and 5/5 mirror parity."""

    def test_five_of_five_root_docs_sha256_mirrors(self):
        pairs = [
            ("install.sh", "docs/install.sh"),
            ("install.ps1", "docs/install.ps1"),
            ("uninstall.sh", "docs/uninstall.sh"),
            ("uninstall.ps1", "docs/uninstall.ps1"),
            ("index.html", "docs/index.html"),
        ]
        for root_rel, docs_rel in pairs:
            self.assertEqual(
                _sha256_file(root_rel),
                _sha256_file(docs_rel),
                f"SHA-256 mirror mismatch: {root_rel} != {docs_rel}",
            )

    def test_install_ps1_fail_closed_contract(self):
        for rel in ("install.ps1", "docs/install.ps1"):
            ps1 = _read(rel)
            self.assertIn("[switch]$SkipChecksum", ps1, rel)
            self.assertIn("[switch]$FromSource", ps1, rel)
            self.assertIn("Assert-NativeSuccess", ps1, rel)
            self.assertIn("Refusing to install unverified binary", ps1, rel)
            self.assertIn("SHA-256 verified ($artifact): $actualHash", ps1, rel)
            self.assertIn('if ($_.Exception.Message -like "SHA-256*")', ps1, rel)
            self.assertNotIn("skipping checksum verification", ps1.lower(), rel)

    def test_install_sh_fail_closed_static_and_behavioral(self):
        for rel in ("install.sh", "docs/install.sh"):
            sh = _read(rel)
            self.assertIn("--skip-checksum", sh, rel)
            self.assertIn("--source", sh, rel)
            self.assertIn("check_binary_arch_compat", sh, rel)
            self.assertIn("Refusing to install unverified binary", sh, rel)
            self.assertIn("SHA-256 verified (${artifact_name}): ${actual}", sh, rel)
            self.assertNotIn("skipping checksum verification", sh.lower(), rel)

        if os.name != "posix":
            self.skipTest("POSIX bash required for behavioral verify_checksum test")

        # Verify --help exits 0 cleanly
        help_proc = subprocess.run(
            ["bash", os.path.join(REPO_ROOT, "install.sh"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("--skip-checksum", help_proc.stdout)

        # Extract verify_checksum() verbatim from install.sh and test all 4 behaviors in isolation
        sh_src = _read("install.sh")
        m = re.search(r"verify_checksum\(\)\s*\{[\s\S]*?\n\}", sh_src)
        self.assertIsNotNone(m, "Could not locate verify_checksum() in install.sh")
        verify_fn_src = m.group(0)

        with tempfile.TemporaryDirectory(prefix="mw_chk_test_") as tmp_dir:
            payload = os.path.join(tmp_dir, "Multi-Writer-Linux.tar.gz")
            with open(payload, "wb") as fh:
                fh.write(b"multi-writer-test-binary-payload-v1.3.0\n")
            with open(payload, "rb") as fh:
                good_hash = hashlib.sha256(fh.read()).hexdigest()
            bad_hash = "0" * 64

            # Create fake curl binary serving controlled SHA256SUMS responses
            fake_bin = os.path.join(tmp_dir, "bin")
            os.makedirs(fake_bin, exist_ok=True)
            fake_curl = os.path.join(fake_bin, "curl")
            with open(fake_curl, "w", encoding="utf-8") as fh:
                fh.write(
                    "#!/usr/bin/env bash\n"
                    "out=''\n"
                    "while [ $# -gt 0 ]; do\n"
                    "  if [ \"$1\" = '-o' ]; then out=\"$2\"; shift 2; else shift; fi\n"
                    "done\n"
                    "if [ \"${MOCK_CURL_MODE:-fail}\" = 'fail' ]; then exit 22; fi\n"
                    "printf '%s\\n' \"$MOCK_SUMS_CONTENT\" > \"$out\"\n"
                    "exit 0\n"
                )
            os.chmod(fake_curl, os.stat(fake_curl).st_mode | stat.S_IXUSR)

            harness = os.path.join(tmp_dir, "harness.sh")
            with open(harness, "w", encoding="utf-8") as fh:
                fh.write(
                    "#!/usr/bin/env bash\n"
                    "set -euo pipefail\n"
                    "RED='' GREEN='' YELLOW='' NC=''\n"
                    f"TMP_DIR={tmp_dir!r}\n"
                    "SKIP_CHECKSUM=\"${TEST_SKIP_CHECKSUM:-0}\"\n"
                    f"{verify_fn_src}\n"
                    f"verify_checksum {payload!r} 'Multi-Writer-Linux.tar.gz' 'https://example.invalid/SHA256SUMS.txt'\n"
                )

            base_env = os.environ.copy()
            base_env["PATH"] = f"{fake_bin}{os.pathsep}{base_env.get('PATH', '')}"

            # Case 1: SHA256SUMS.txt unavailable -> MUST fail closed (exit 1)
            env1 = dict(base_env, MOCK_CURL_MODE="fail", TEST_SKIP_CHECKSUM="0")
            p1 = subprocess.run(["bash", harness], env=env1, capture_output=True, text=True, check=False)
            self.assertNotEqual(p1.returncode, 0, "Expected fail-closed exit when SHA256SUMS.txt unavailable")
            self.assertIn("Refusing to install unverified binary", p1.stderr)

            # Case 2: SHA256SUMS.txt missing artifact entry -> MUST fail closed (exit 1)
            env2 = dict(base_env, MOCK_CURL_MODE="ok", MOCK_SUMS_CONTENT=f"{good_hash}  Other-File.tar.gz", TEST_SKIP_CHECKSUM="0")
            p2 = subprocess.run(["bash", harness], env=env2, capture_output=True, text=True, check=False)
            self.assertNotEqual(p2.returncode, 0, "Expected fail-closed exit when artifact entry missing")

            # Case 3: SHA-256 mismatch -> MUST fail closed (exit 1)
            env3 = dict(base_env, MOCK_CURL_MODE="ok", MOCK_SUMS_CONTENT=f"{bad_hash}  Multi-Writer-Linux.tar.gz", TEST_SKIP_CHECKSUM="0")
            p3 = subprocess.run(["bash", harness], env=env3, capture_output=True, text=True, check=False)
            self.assertNotEqual(p3.returncode, 0, "Expected fail-closed exit on SHA-256 mismatch")
            self.assertIn("SHA-256 mismatch", p3.stderr)

            # Case 4: Valid SHA-256 match -> MUST pass and print verified fingerprint
            env4 = dict(base_env, MOCK_CURL_MODE="ok", MOCK_SUMS_CONTENT=f"{good_hash}  Multi-Writer-Linux.tar.gz", TEST_SKIP_CHECKSUM="0")
            p4 = subprocess.run(["bash", harness], env=env4, capture_output=True, text=True, check=False)
            self.assertEqual(p4.returncode, 0, f"Expected pass on valid checksum: {p4.stderr}")
            self.assertIn(good_hash, p4.stdout)

            # Case 5: Explicit --skip-checksum opt-out -> passes with warning even when curl fails
            env5 = dict(base_env, MOCK_CURL_MODE="fail", TEST_SKIP_CHECKSUM="1")
            p5 = subprocess.run(["bash", harness], env=env5, capture_output=True, text=True, check=False)
            self.assertEqual(p5.returncode, 0, f"Expected pass with explicit --skip-checksum: {p5.stderr}")
            self.assertIn("WARNING", p5.stdout)


class TestDocsAndReadmeSecurityDocumentation(unittest.TestCase):
    """Ensures README.md, docs/index.html, and index.html clearly document security & verification."""

    def test_readme_and_landing_pages_include_supply_chain_controls(self):
        for rel in ("README.md", "docs/index.html", "index.html"):
            txt = _read(rel)
            for token in (
                "SECURITY.md",
                "THIRD_PARTY_NOTICES.md",
                "ClamAV",
                "gh attestation verify",
                "SPDX",
                "Multi-Writer-sbom.spdx.json",
                "SHA256SUMS.txt",
                "smollm2:1.7b",
                "PySide6",
                "-SkipChecksum",
                "--skip-checksum",
            ):
                self.assertIn(token, txt, f"{rel} missing security/verification token: {token}")


if __name__ == "__main__":
    unittest.main()
