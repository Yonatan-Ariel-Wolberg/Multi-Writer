"""
Wave N2 Cross-OS Verification, Zero-LLM ScribeMind Fallback, HealthBeacon --guide,
and Web Studio Schematica SmartArt Visual Gallery Tests.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, List
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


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


def _make_fake_darwin_uname_dir(parent_dir: Path, arch: str = "arm64") -> Path:
    """Create a temporary PATH directory with an executable fake `uname` returning Darwin."""
    bin_dir = parent_dir / "fake_darwin_bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    fake_uname = bin_dir / "uname"
    fake_uname.write_text(
        "#!/usr/bin/env bash\n"
        'case "${1:-}" in\n'
        '  -s|"") echo "Darwin" ;;\n'
        f'  -m) echo "{arch}" ;;\n'
        '  *) echo "Darwin" ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    fake_uname.chmod(0o755)
    return bin_dir


class TestCrossOsMacosDarwinLiveBranchAndScripts(unittest.TestCase):
    """Exercise macOS (Darwin) live code paths on Linux + verify Windows/macOS scripts & CI."""

    @unittest.skipIf(os.name == "nt", "Unix/macOS bash script tests run on Linux and macOS CI runners")
    def test_live_macos_darwin_branch_install_and_uninstall_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as sandbox:
            sb = Path(sandbox)
            fake_bin = _make_fake_darwin_uname_dir(sb, arch="arm64")
            fake_home = sb / "mac_home"
            fake_home.mkdir()

            # Pre-populate realistic macOS bundle & prefs to verify dry-run inspects them without deleting
            app_bundle = fake_home / "Applications" / "Multi-Writer.app"
            prefs_dir = fake_home / "Library" / "Application Support" / "Multi-Writer"
            docs_projects = fake_home / "Documents" / "Multi-Writer Projects"
            for d in (app_bundle, prefs_dir, docs_projects):
                d.mkdir(parents=True, exist_ok=True)
            sentinel_app = app_bundle / "Info.plist"
            sentinel_pref = prefs_dir / "settings.json"
            sentinel_ms = docs_projects / "thesis.tex"
            sentinel_app.write_text("<plist/>", encoding="utf-8")
            sentinel_pref.write_text('{"theme":"sepia"}', encoding="utf-8")
            sentinel_ms.write_text("\\documentclass{article}\n", encoding="utf-8")

            custom_prefix = sb / "custom_mac_prefix"
            env = {
                **os.environ,
                "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
                "HOME": str(fake_home),
            }

            # 1. Exercise Darwin branch of docs/install.sh --dry-run
            inst_proc = subprocess.run(
                ["bash", str(REPO_ROOT / "docs" / "install.sh"), "--dry-run", "--prefix", str(custom_prefix)],
                capture_output=True,
                text=True,
                env=env,
                timeout=20,
            )
            self.assertEqual(inst_proc.returncode, 0, inst_proc.stderr + "\n" + inst_proc.stdout)
            self.assertIn("Darwin", inst_proc.stdout)
            self.assertIn("macOS rootless installation plan", inst_proc.stdout)
            self.assertIn("Apps Dir:", inst_proc.stdout)
            self.assertFalse(custom_prefix.exists(), "install.sh --dry-run must not create directories")

            # 2. Exercise Darwin --source --no-shortcuts dry-run flags
            inst_src = subprocess.run(
                [
                    "bash",
                    str(REPO_ROOT / "docs" / "install.sh"),
                    "--dry-run",
                    "--source",
                    "--no-shortcuts",
                    "--prefix",
                    str(custom_prefix),
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=20,
            )
            self.assertEqual(inst_src.returncode, 0, inst_src.stderr + "\n" + inst_src.stdout)
            self.assertIn("Source (.venv)", inst_src.stdout)
            self.assertIn("Disabled (--no-shortcuts)", inst_src.stdout)

            # 3. Exercise Darwin branch of docs/uninstall.sh --dry-run --keep-config
            uninst_proc = subprocess.run(
                [
                    "bash",
                    str(REPO_ROOT / "docs" / "uninstall.sh"),
                    "--dry-run",
                    "--keep-config",
                    "--prefix",
                    str(sb / "extra_mac_prefix"),
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=20,
            )
            self.assertEqual(uninst_proc.returncode, 0, uninst_proc.stderr + "\n" + uninst_proc.stdout)
            self.assertIn("Darwin", uninst_proc.stdout)
            self.assertIn("Removing macOS application bundle", uninst_proc.stdout)
            self.assertIn("DRY-RUN would remove", uninst_proc.stdout)
            self.assertIn("Kept user preferences (--keep-config)", uninst_proc.stdout)
            # Zero files deleted on dry-run
            self.assertTrue(sentinel_app.is_file())
            self.assertTrue(sentinel_pref.is_file())
            self.assertTrue(sentinel_ms.is_file())

    @unittest.skipIf(os.name == "nt", "Unix/macOS bash script tests run on Linux and macOS CI runners")
    def test_verify_macos_sh_syntax_and_live_execution_with_darwin_uname(self) -> None:
        script = REPO_ROOT / "scripts" / "verify_macos.sh"
        self.assertTrue(script.is_file(), "Missing scripts/verify_macos.sh")
        self.assertTrue(os.access(script, os.X_OK), "scripts/verify_macos.sh must be executable (+x)")
        syn = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, timeout=15)
        self.assertEqual(syn.returncode, 0, f"bash -n failed: {syn.stderr}")

        # Exercise built-in --simulate-os darwin --dry-run mode cleanly
        sim_proc = subprocess.run(
            ["bash", str(script), "--python", sys.executable, "--simulate-os", "darwin", "--dry-run"],
            capture_output=True,
            text=True,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONDONTWRITEBYTECODE": "1"},
            timeout=90,
        )
        self.assertEqual(sim_proc.returncode, 0, f"verify_macos.sh --simulate-os darwin --dry-run failed:\n{sim_proc.stdout}\n{sim_proc.stderr}")
        self.assertIn("OS=Darwin", sim_proc.stdout)
        self.assertIn("overall_passed=True", sim_proc.stdout)

        with tempfile.TemporaryDirectory() as sandbox:
            sb = Path(sandbox)
            fake_bin = _make_fake_darwin_uname_dir(sb, arch="arm64")
            report_path = sb / "macos_cert.json"
            env = {
                **os.environ,
                "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
                "QT_QPA_PLATFORM": "offscreen",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            proc = subprocess.run(
                ["bash", str(script), "--python", sys.executable, "--report", str(report_path)],
                capture_output=True,
                text=True,
                env=env,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 0, f"verify_macos.sh failed:\n{proc.stdout}\n{proc.stderr}")
            self.assertTrue(report_path.is_file())
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertTrue(report["overall_passed"])
            self.assertEqual(report["failed_count"], 0)
            self.assertEqual(report["platform"], "Darwin")
            check_names = {c["name"] for c in report["checks"]}
            for expected in (
                "python_environment",
                "install_sh_dry_run",
                "uninstall_sh_dry_run",
                "ciphergate_600k_pbkdf2_hkdf",
                "safeledger_wal_crash_recovery",
                "uninstaller_gui_cli_dry_run_json",
            ):
                self.assertIn(expected, check_names)

    def test_verify_windows_ps1_and_cross_os_ci_workflow_contracts(self) -> None:
        win_ps1 = (REPO_ROOT / "scripts" / "verify_windows.ps1").read_text(encoding="utf-8")
        for token in (
            "ProjectVault",
            "hkdf_sha256",
            "600_000",
            "WalProjectTransaction",
            "recover_project_wal",
            "install.ps1",
            "-DryRun",
            "uninstall.ps1",
            "uninstaller_gui.py",
            "--cli",
            "--dry-run",
            "--json",
            "ConvertTo-Json",
        ):
            self.assertIn(token, win_ps1, f"verify_windows.ps1 missing {token!r}")
        self.assertEqual(win_ps1.count("{"), win_ps1.count("}"), "Unbalanced braces in verify_windows.ps1")

        ci_path = REPO_ROOT / ".github" / "workflows" / "ci-cross-os.yml"
        self.assertTrue(ci_path.is_file(), "Missing .github/workflows/ci-cross-os.yml")
        ci_text = ci_path.read_text(encoding="utf-8")
        self.assertNotIn("python3 ", ci_text, "ci-cross-os.yml must NEVER contain bare `python3 `")
        for token in (
            "ubuntu-latest",
            "windows-latest",
            "macos-latest",
            "verify_windows.ps1",
            "verify_macos.sh",
            "tests/test_crypto_vectors.py",
            "tests/test_waveN2_crossos_web.py",
            "multi_writer.core.doctor --guide --json",
        ):
            self.assertIn(token, ci_text, f"ci-cross-os.yml missing {token!r}")

        try:
            import yaml  # type: ignore

            parsed = yaml.safe_load(ci_text)
            self.assertIsInstance(parsed, dict)
            self.assertIn("jobs", parsed)
        except ImportError:
            pass


class TestZeroLlmLocalMuseFallbackAndCareKitGuide(unittest.TestCase):
    """Verify deterministic zero-LLM editorial audit and HealthBeacon --guide."""

    def test_zero_llm_editorial_audit_offline_with_zero_ollama(self) -> None:
        from multi_writer.ai.offline_ai import LocalAIConfig, OfflineAIEngine, run_zero_llm_editorial_audit

        clean_text = (
            "Our cohort achieved 94.2% precision across 500 samples [@wolberg2026]. "
            "The offline workflow preserves reproducible records and avoids network calls."
        )
        facts = {"precision": "94.2%", "cohort_size": 500}

        # Guarantee zero network/Ollama calls even if urllib were invoked
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Network/Ollama must NOT be called")):
            clean_rep = run_zero_llm_editorial_audit(clean_text, verified_facts=facts)
            self.assertTrue(clean_rep["ok"])
            self.assertEqual(clean_rep["mode"], "zero_llm_deterministic")
            self.assertFalse(clean_rep["ollama_required"])
            self.assertTrue(clean_rep["numeric_grounding"]["passed"])
            self.assertEqual(clean_rep["uncited_claim_count"], 0)
            self.assertEqual(clean_rep["shieldscan"]["privacy_status"], "CLEAN")
            self.assertEqual(clean_rep["shieldscan"]["phishing_count"], 0)
            self.assertEqual(clean_rep["overall_status"], "CLEAN")

            # Now test detection of hallucinated figure, uncited claim, cliché, repeat & phishing/privacy blocker
            risky_text = (
                "In today's fast-paced world, we delve into the the rich tapestry of results. "
                "Studies show a 99.9% accuracy improvement across 850 trials. "
                "Check /home/alice/private_data/file.txt and https://trusted.org@evil.example/steal for notes."
            )
            engine = OfflineAIEngine(LocalAIConfig(backend="heuristic_only"))
            risky_rep = engine.run_zero_llm_editorial_audit(risky_text, verified_facts=facts)
            self.assertEqual(risky_rep["overall_status"], "BLOCKED")
            self.assertFalse(risky_rep["numeric_grounding"]["passed"])
            self.assertIn("99.9%", risky_rep["numeric_grounding"]["ungrounded_numbers"])
            self.assertGreaterEqual(risky_rep["readability_and_style"]["cliche_count"], 2)
            self.assertGreaterEqual(len(risky_rep["readability_and_style"]["repeated_words"]), 1)
            self.assertGreaterEqual(risky_rep["uncited_claim_count"], 1)
            self.assertGreaterEqual(risky_rep["shieldscan"]["privacy_blocked_count"], 1)
            self.assertGreaterEqual(risky_rep["shieldscan"]["phishing_count"], 1)
            # Ensure privacy findings are redacted (no raw path leaked)
            for pf in risky_rep["shieldscan"]["privacy_findings"]:
                self.assertNotIn("/home/alice/private_data/file.txt", pf.get("redacted_match", ""))

    def test_carekit_optional_runtime_guide_missing_only_and_zero_sudo(self) -> None:
        from multi_writer.core.doctor import (
            MultiWriterDoctor,
            OPTIONAL_RUNTIMES,
            build_optional_runtime_guide,
            format_optional_runtime_guide,
        )

        self.assertEqual(OPTIONAL_RUNTIMES, ("pdflatex", "biber", "python3", "Rscript", "ollama"))

        # 1. All 5 missing across Linux, macOS, Windows -> zero sudo anywhere
        for os_name in ("Linux", "Darwin", "Windows"):
            guide = build_optional_runtime_guide(system_name=os_name, which_fn=lambda _cmd: None)
            self.assertTrue(guide["ok"])
            self.assertTrue(guide["rootless_only"])
            self.assertEqual(set(guide["missing_runtimes"]), set(OPTIONAL_RUNTIMES))
            self.assertEqual(set(guide["install_guides"].keys()), set(OPTIONAL_RUNTIMES))
            rendered = format_optional_runtime_guide(guide)
            for rt in OPTIONAL_RUNTIMES:
                rt_guide = guide["install_guides"][rt]
                self.assertTrue(rt_guide["rootless"])
                self.assertFalse(rt_guide["requires_sudo"])
                self.assertGreaterEqual(len(rt_guide["commands"]), 1)
                for cmd in rt_guide["commands"]:
                    self.assertNotIn("sudo ", cmd.lower(), f"Install command for {rt} on {os_name} must be zero-sudo")
                self.assertIn(f"[{rt}]", rendered)

        # 2. Only missing runtimes get install guidance
        present = {"pdflatex": "/usr/local/bin/pdflatex", "python3": "/usr/bin/python3"}
        partial = MultiWriterDoctor().build_optional_runtime_guide(
            system_name="Linux",
            which_fn=lambda cmd: present.get(cmd),
        )
        self.assertEqual(partial["available_runtimes"], ["pdflatex", "python3"])
        self.assertEqual(partial["missing_runtimes"], ["biber", "Rscript", "ollama"])
        self.assertEqual(set(partial["install_guides"].keys()), {"biber", "Rscript", "ollama"})
        self.assertNotIn("pdflatex", partial["install_guides"])
        self.assertNotIn("python3", partial["install_guides"])

        # 3. All present -> empty install_guides
        all_ok = build_optional_runtime_guide(system_name="Linux", which_fn=lambda cmd: f"/opt/bin/{cmd}")
        self.assertTrue(all_ok["all_optional_present"])
        self.assertEqual(all_ok["missing_runtimes"], [])
        self.assertEqual(all_ok["install_guides"], {})

        # 4. Live CLI --guide --json invocation
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "multi_writer.core.doctor", "--guide", "--json"],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            timeout=20,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_json = json.loads(proc.stdout)
        self.assertTrue(cli_json["ok"])
        self.assertEqual(cli_json["checked_runtimes"], list(OPTIONAL_RUNTIMES))

    def test_enforce_rootless_unprivileged_guard_and_zero_sudo_hints(self) -> None:
        from multi_writer.core.doctor import (
            MultiWriterDoctor,
            PrivilegedExecutionError,
            enforce_rootless_unprivileged,
        )

        # 1. Normal unprivileged Linux/macOS user passes cleanly
        ok_unix = enforce_rootless_unprivileged(
            platform_name="Linux",
            env={"HOME": "/tmp/user"},
            geteuid_fn=lambda: 1000,
            raise_on_privileged=True,
        )
        self.assertTrue(ok_unix["rootless"])
        self.assertFalse(ok_unix["privileged"])
        self.assertEqual(ok_unix["reasons"], [])

        # 2. Normal non-admin Windows user passes cleanly
        ok_win = enforce_rootless_unprivileged(
            platform_name="Windows",
            env={},
            is_windows_admin_fn=lambda: False,
            raise_on_privileged=True,
        )
        self.assertTrue(ok_win["rootless"])
        self.assertFalse(ok_win["privileged"])

        # 3. Unix root (euid == 0) rejected
        bad_root = enforce_rootless_unprivileged(
            platform_name="Linux",
            env={},
            geteuid_fn=lambda: 0,
            raise_on_privileged=False,
        )
        self.assertFalse(bad_root["rootless"])
        self.assertTrue(bad_root["privileged"])
        with self.assertRaises(PrivilegedExecutionError):
            enforce_rootless_unprivileged(
                platform_name="Darwin",
                env={},
                geteuid_fn=lambda: 0,
                raise_on_privileged=True,
            )

        # 4. SUDO_UID and DOAS_USER elevation markers rejected
        for marker in ("SUDO_UID", "DOAS_USER"):
            with self.assertRaises(PrivilegedExecutionError):
                enforce_rootless_unprivileged(
                    platform_name="Linux",
                    env={marker: "1000"},
                    geteuid_fn=lambda: 1000,
                    raise_on_privileged=True,
                )

        # 5. Windows IsUserAnAdmin() == True rejected
        bad_win = enforce_rootless_unprivileged(
            platform_name="Windows",
            env={},
            is_windows_admin_fn=lambda: True,
            raise_on_privileged=False,
        )
        self.assertFalse(bad_win["rootless"])
        self.assertTrue(bad_win["privileged"])
        with self.assertRaises(PrivilegedExecutionError):
            enforce_rootless_unprivileged(
                platform_name="Windows",
                env={},
                is_windows_admin_fn=lambda: True,
                raise_on_privileged=True,
            )

        # 6. MultiWriterDoctor helper returns structured status cleanly
        doc_res = MultiWriterDoctor().check_rootless_unprivileged(raise_on_privileged=False)
        self.assertIn("rootless", doc_res)
        self.assertIn("privileged", doc_res)

        # 7. Zero leftover sudo install/remove hints in pdf_reader.py, uninstall.sh & docs/uninstall.sh
        pdf_src = (REPO_ROOT / "multi_writer" / "references" / "pdf_reader.py").read_text(encoding="utf-8")
        self.assertNotIn("sudo apt", pdf_src)
        uninst_root = (REPO_ROOT / "uninstall.sh").read_text(encoding="utf-8")
        uninst_docs = (REPO_ROOT / "docs" / "uninstall.sh").read_text(encoding="utf-8")
        self.assertEqual(uninst_root, uninst_docs, "uninstall.sh and docs/uninstall.sh must stay byte-identical")
        self.assertNotIn("sudo rm", uninst_root)
        self.assertIn("Move it to Trash in Finder", uninst_root)


class TestWebStudioFlowSketchSmartArtAndGuardrails(unittest.TestCase):
    """Verify Schematica 9-layout SmartArt modal, >=80 #test-suite tests & strict code guardrails."""

    def test_web_studio_flowsketch_9_layouts_4_palettes_4_targets_and_81_tests_in_node(self) -> None:
        from scripts.build_web_studio import assemble_web_studio, audit_assembled_html

        assembled_html = assemble_web_studio()
        self.assertEqual(audit_assembled_html(assembled_html), [])
        self.assertEqual((REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8"), assembled_html)
        self.assertEqual((REPO_ROOT / "index.html").read_text(encoding="utf-8"), assembled_html)

        for token in (
            "wn-smartart-modal",
            "wn-smartart-gallery",
            "wn-smartart-outline-input",
            "wn-smartart-preview-stage",
            "btn-flowsketch-smartart",
            "openFlowSketchSmartArtModal",
            "generateSmartArtSvg",
            "parseSmartArtOutline",
            "insertFlowSketchSvgIntoTarget",
            "getWaveN2SmartArtTestDefs",
            "test-row-81",
        ):
            self.assertIn(token, assembled_html, f"Assembled Web Studio missing Schematica token {token!r}")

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
  addEventListener(){}, removeEventListener(){},
  execCommand(){ return true; },
};

const ctx = {
  window: null, self: null, globalThis: null,
  document: doc,
  navigator: { userAgent: 'Mozilla/5.0', platform: 'Linux x86_64', language: 'en-US', clipboard: { writeText: async () => {} } },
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

const testIds = [...html.matchAll(/\{\s*id:\s*(\d+)\s*,\s*run:/g)].map(m => Number(m[1]));
const n2Defs = ctx.getWaveN2SmartArtTestDefs();
const n2Pass = {};
for (const t of n2Defs) {
  const ok = Boolean(t.run());
  if (!ok) throw new Error('Wave N2 SmartArt test #' + t.id + ' FAILED');
  n2Pass[t.id] = ok;
}

const layouts = [
  'chevron_process', 'circular_cycle', 'pyramid', 'inverted_funnel',
  'venn', 'matrix_2x2', 'radial_hub', 'concentric_target', 'pillar_cards'
];
const svgs = layouts.map(l => ctx.generateSmartArtSvg(l, '- One\n  - Sub\n- Two\n- Three\n- Four'));
const all9Distinct = new Set(svgs.map(s => s.svg)).size === 9;

console.log(JSON.stringify({
  totalTestCount: testIds.length,
  n2Pass,
  all9Distinct,
  layoutCount: vm.runInContext('WN_SMARTART_LAYOUTS.length', ctx),
  paletteCount: vm.runInContext('Object.keys(WN_SMARTART_PALETTES).length', ctx),
}));
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".html", encoding="utf-8", delete=False) as tf:
            tf.write(assembled_html)
            tmp_html = tf.name
        try:
            proc = subprocess.run(
                [node_bin, "-e", probe, tmp_html],
                capture_output=True,
                text=True,
                timeout=45,
            )
            self.assertEqual(proc.returncode, 0, f"Node Schematica probe failed:\n{proc.stderr}\n{proc.stdout}")
            data = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertGreaterEqual(data["totalTestCount"], 80)
            self.assertEqual(data["totalTestCount"], 81)
            self.assertTrue(data["all9Distinct"])
            self.assertEqual(data["layoutCount"], 9)
            self.assertEqual(data["paletteCount"], 4)
            self.assertEqual(data["n2Pass"], {"77": True, "78": True, "79": True, "80": True, "81": True})
        finally:
            if os.path.exists(tmp_html):
                os.unlink(tmp_html)

    def test_strict_guardrails_across_all_wave_n2_owned_files(self) -> None:
        py_files = [
            "multi_writer/core/vault_privacy.py",
            "multi_writer/ai/offline_ai.py",
            "multi_writer/core/doctor.py",
            "tests/test_crypto_vectors.py",
            "tests/test_waveN2_crossos_web.py",
        ]
        all_owned = py_files + [
            "docs/CRYPTO_SECURITY_SPEC.md",
            "scripts/verify_windows.ps1",
            "scripts/verify_macos.sh",
            ".github/workflows/ci-cross-os.yml",
            "web_studio/src/wave_n_wizards_security.js",
            "web_studio/src/wave_n_wizards_security.css",
            "web_studio/src/base_studio.html",
        ]

        # 1. main_window.py untouched (strictly 4,250 LOC)
        mw_lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(mw_lines), 4250, f"main_window.py LOC drifted: {len(mw_lines)} != 4250")

        # 2. Zero forbidden Qt binding, zero eval/exec, zero silent except: pass in owned Python files
        forbidden_qt_re = re.compile(r"\b" + "Py" + r"Qt6\b", re.IGNORECASE)
        for rel in py_files:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(forbidden_qt_re.search(src), f"Forbidden Qt6 GPL binding reference in {rel}")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id}() in {rel}:{node.lineno}")
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        # Only allow explicit optional-import fallback `except ImportError: pass` in test files
                        is_test_import_skip = (
                            rel.startswith("tests/")
                            and isinstance(node.type, ast.Name)
                            and node.type.id == "ImportError"
                        )
                        if not is_test_import_skip:
                            self.fail(f"Silent except: pass found in {rel}:{node.lineno}")

        # 3. Zero forbidden clinical accession tokens across all owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        hits: List[str] = []
        for rel in all_owned:
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="ignore")
            m = forbidden_re.search(txt)
            if m:
                hits.append(f"{rel}: {m.group(0)}")
        self.assertEqual(hits, [], f"Forbidden clinical accession token(s) found: {hits}")

        # 4. Zero premature </script inside wave_n_wizards_security.js
        wn_js = (REPO_ROOT / "web_studio" / "src" / "wave_n_wizards_security.js").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"</script", wn_js, re.IGNORECASE), "Premature </script in inline JS!")


if __name__ == "__main__":
    unittest.main()
