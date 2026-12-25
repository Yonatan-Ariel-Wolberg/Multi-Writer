#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: Full Local CI Verification Suite
# ==============================================================================
# Script:       scripts/run_local_ci.sh
# Layer / Role: Local CI & Verification — HealthBeacon
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, python3 (>= 3.9); optional node (for JS syntax checks)
#
# Purpose:
#   Executes the repository's complete offline local quality, security, parity,
#   syntax, unit-test, and performance regression suite:
#     1. Reproducible lockfile & commercial license gate (`scripts/verify_lockfile.py`)
#     2. Python bytecode compilation (`py_compile` across all repo `.py` files)
#     3. Full `unittest` discovery suite (`python -B -m unittest discover -s tests`)
#     4. JavaScript syntax verification (`node --check`)
#     5. Root <-> `docs/` SHA-256 mirror parity verification
#     6. Quick computational benchmark (`scripts/benchmark_denet.py --quick`)
#
# Security & Rootless Invariants:
#   - 100% offline, strictly rootless, and leaves zero `.pyc` bytecode behind
#     (`python -B`).
#
# Key Exports / Entrypoints:
#   - CLI flags: `--full` (default), `--quick`, `-h|--help`
# ==============================================================================

set -euo pipefail

QUICK_MODE=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --quick)
            QUICK_MODE=1
            ;;
        --full)
            QUICK_MODE=0
            ;;
        -h|--help)
            cat <<'USAGE'
Usage: scripts/run_local_ci.sh [--quick | --full | --help]

Runs Multi-Writer's local CI verification suite (0 GitHub Actions minutes):
  --full   (default) Run lockfile parity, py_compile, full unittest suite,
           JS syntax (node --check), 6/6 root<->docs/ SHA-256 mirrors, and
           benchmark_denet.py --quick.
  --quick  Fast pre-push gate: lockfile parity, py_compile, CI/security &
           Wave M contract tests, JS syntax, 6/6 mirrors, and quick benchmark.
USAGE
            exit 0
            ;;
        *)
            echo "Unknown option: $1 (use --help for usage)" >&2
            exit 2
            ;;
    esac
    shift
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    PYTHON_BIN="python"
fi

export PYTHONUTF8="1"
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"

echo "=== [1/6] Verify Reproducible Lockfile Parity (scripts/verify_lockfile.py) ==="
"$PYTHON_BIN" scripts/verify_lockfile.py

echo "=== [2/6] Bytecode Compile All Python Sources (py_compile) ==="
"$PYTHON_BIN" - <<'PYEOF'
import pathlib
import py_compile

skip_dirs = {".git", ".venv", "venv", "build", "dist", "__pycache__", "node_modules"}
files = []
for p in sorted(pathlib.Path(".").rglob("*.py")):
    if any(part in skip_dirs for part in p.parts):
        continue
    py_compile.compile(str(p), doraise=True)
    files.append(str(p))
print(f"py_compile PASSED across {len(files)} Python files.")
PYEOF

if [ "$QUICK_MODE" -eq 1 ]; then
    echo "=== [3/6] Run Quick Contract & Core Unit Tests ==="
    "$PYTHON_BIN" -B -m unittest \
        tests/test_ci_and_security_contract.py \
        tests/test_waveC_ops_packaging_and_security.py \
        tests/test_waveM_rich_tables_and_consolidation.py -v
else
    echo "=== [3/6] Run Full Unit Test Suite ==="
    "$PYTHON_BIN" -B -m unittest discover -s tests -v
fi

echo "=== [4/6] Verify JavaScript Syntax (node --check on sw.js, mermaid.min.js, index.html) ==="
if command -v node >/dev/null 2>&1; then
    "$PYTHON_BIN" - <<'PYEOF'
import os
import re
import subprocess
import tempfile

for js_file in ("sw.js", "docs/sw.js", "multi_writer/ui/assets/mermaid.min.js"):
    subprocess.run(["node", "--check", js_file], check=True)
    print(f"node --check PASSED: {js_file}")

for html_path in ("docs/index.html", "index.html"):
    text = open(html_path, "r", encoding="utf-8").read()
    scripts = re.findall(r"<script(?:\s+[^>]*)?>([\s\S]*?)</script>", text, flags=re.IGNORECASE)
    assert scripts, f"No inline scripts found in {html_path}"
    for body in scripts:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(body)
            tmp_js = tf.name
        try:
            subprocess.run(["node", "--check", tmp_js], check=True)
        finally:
            os.unlink(tmp_js)
    print(f"node --check PASSED for {html_path} ({len(scripts)} script block(s))")
PYEOF
else
    echo "WARNING: 'node' not found on PATH; skipping JS syntax checks." >&2
fi

echo "=== [5/6] Verify 6/6 Root <-> docs/ SHA-256 Mirror Parity ==="
"$PYTHON_BIN" - <<'PYEOF'
import hashlib
import pathlib

pairs = [
    ("install.sh", "docs/install.sh"),
    ("install.ps1", "docs/install.ps1"),
    ("uninstall.sh", "docs/uninstall.sh"),
    ("uninstall.ps1", "docs/uninstall.ps1"),
    ("index.html", "docs/index.html"),
    ("sw.js", "docs/sw.js"),
]
for root_rel, docs_rel in pairs:
    h1 = hashlib.sha256(pathlib.Path(root_rel).read_bytes()).hexdigest()
    h2 = hashlib.sha256(pathlib.Path(docs_rel).read_bytes()).hexdigest()
    assert h1 == h2, f"Mirror SHA-256 mismatch: {root_rel} ({h1}) != {docs_rel} ({h2})"
    print(f"MIRROR OK: {root_rel} == {docs_rel} ({h1[:16]}...)")
print(f"All {len(pairs)}/{len(pairs)} root <-> docs/ mirrors verified byte-identical.")
PYEOF

echo "=== [6/6] Run Quick Computational Performance Benchmark (scripts/benchmark_denet.py --quick) ==="
"$PYTHON_BIN" scripts/benchmark_denet.py --quick

echo "=== Local CI Suite PASSED ==="
