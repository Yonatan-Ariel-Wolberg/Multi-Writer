#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: macOS One-Command Self-Certification Verifier
# ==============================================================================
# Script:       scripts/verify_macos.sh
# Layer / Role: Verification & Operations — HealthBeacon / KeystoneLock / AnchorWAL
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, python3 (>= 3.9 stdlib), mktemp, uname, grep
#
# Purpose:
#   Executes an isolated, read-only/hermetic 6-check self-certification suite
#   and writes a deterministic JSON pass/fail report:
#     1. Host OS & Python >= 3.9 runtime + SQLite PRAGMA & PBKDF2 availability
#     2. install.sh --dry-run (isolated temp HOME + custom prefix, 0 mutations)
#     3. uninstall.sh --dry-run (sentinel file verified untouched)
#     4. KeystoneLock (600k PBKDF2-HMAC-SHA256, RFC 5869 HKDF-SHA256 Test Case 1,
#        ProjectVault roundtrip + 1-bit tamper rejection, ProjectPasswordGate)
#     5. AnchorWAL WAL mid-write crash injection & bit-exact rollback check
#     6. uninstaller_gui.py --cli --dry-run --json contract check
#
# Security & Rootless Invariants:
#   - 100% rootless user-space execution; all probe files live inside an
#     ephemeral `mktemp -d` directory cleaned via `trap cleanup EXIT`.
#   - Uses `python3 -B` / `PYTHONDONTWRITEBYTECODE=1` to leave the repo clean.
#   - Never writes to real `$HOME` or real installation directories.
#
# Key Exports / Entrypoints:
#   - CLI flags: `--report <path.json>`, `--python <bin>`,
#                `--simulate-os darwin`, `--dry-run`, `-h|--help`
#   - Shell helpers: `cleanup()`, `record_check()`
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPORT_PATH=""
PYTHON_BIN=""
SIMULATE_OS=""
DRY_RUN_MODE=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --report)
            shift
            if [ "$#" -lt 1 ]; then
                echo "ERROR: --report requires a file path." >&2
                exit 2
            fi
            REPORT_PATH="$1"
            shift
            ;;
        --report=*)
            REPORT_PATH="${1#*=}"
            shift
            ;;
        --python)
            shift
            if [ "$#" -lt 1 ]; then
                echo "ERROR: --python requires a Python executable path." >&2
                exit 2
            fi
            PYTHON_BIN="$1"
            shift
            ;;
        --python=*)
            PYTHON_BIN="${1#*=}"
            shift
            ;;
        --simulate-os)
            shift
            if [ "$#" -lt 1 ]; then
                echo "ERROR: --simulate-os requires an OS name (e.g. darwin)." >&2
                exit 2
            fi
            SIMULATE_OS="$1"
            shift
            ;;
        --simulate-os=*)
            SIMULATE_OS="${1#*=}"
            shift
            ;;
        --dry-run)
            DRY_RUN_MODE=1
            shift
            ;;
        -h|--help)
            echo "Multi-Writer macOS Self-Certification Verifier"
            echo "Usage: scripts/verify_macos.sh [--report <path.json>] [--python <python-bin>] [--simulate-os darwin] [--dry-run]"
            exit 0
            ;;
        *)
            echo "ERROR: Unknown option: $1" >&2
            exit 2
            ;;
    esac
done

if [ -z "$PYTHON_BIN" ]; then
    if command -v python3 >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v python3)"
    elif command -v python >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v python)"
    else
        echo "ERROR: No python3 or python executable found on PATH." >&2
        exit 1
    fi
fi

# Always isolate temp artifacts under mktemp -d and reclaim them on any exit path.
TMP_WORK="$(mktemp -d)"
cleanup() {
    rm -rf "$TMP_WORK"
}
trap cleanup EXIT

if [ -z "$REPORT_PATH" ]; then
    if [ "$DRY_RUN_MODE" -eq 1 ]; then
        REPORT_PATH="${TMP_WORK}/macos_verification_report.json"
    else
        REPORT_PATH="${REPO_ROOT}/macos_verification_report.json"
    fi
fi

# Optional Darwin/arm64 shim allows Linux CI runners to exercise macOS install/uninstall
# dry-run branches deterministically without modifying host binaries.
if [ -n "$SIMULATE_OS" ]; then
    SIM_LOWER="$(printf '%s' "$SIMULATE_OS" | tr '[:upper:]' '[:lower:]')"
    if [ "$SIM_LOWER" = "darwin" ] || [ "$SIM_LOWER" = "macos" ]; then
        FAKE_BIN="${TMP_WORK}/sim_uname_bin"
        mkdir -p "$FAKE_BIN"
        cat <<'EOF' > "${FAKE_BIN}/uname"
#!/usr/bin/env bash
case "${1:-}" in
  -s|"") echo "Darwin" ;;
  -m) echo "arm64" ;;
  *) echo "Darwin" ;;
esac
EOF
        chmod +x "${FAKE_BIN}/uname"
        export PATH="${FAKE_BIN}:${PATH}"
    fi
fi

RESULTS_NDJSON="${TMP_WORK}/results.ndjson"
: > "$RESULTS_NDJSON"

record_check() {
    local name="$1"
    local passed="$2"
    local detail="$3"
    "$PYTHON_BIN" -B - "$RESULTS_NDJSON" "$name" "$passed" "$detail" <<'PYEOF'
import json, sys
out_file, name, passed_raw, detail = sys.argv[1:5]
passed = passed_raw.lower() == "true"
with open(out_file, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"name": name, "passed": passed, "detail": detail}) + "\n")
tag = "PASS" if passed else "FAIL"
print(f"[{tag}] {name}: {detail}")
PYEOF
}

DETECTED_OS="$(uname -s)"
DETECTED_ARCH="$(uname -m)"

# ----------------------------------------------------------------------
# Check 1: Python Runtime & Core Stdlib Capabilities
# ----------------------------------------------------------------------
PY_VER_OUT=""
if PY_VER_OUT="$("$PYTHON_BIN" -B - <<'PYEOF' 2>&1
import hashlib, secrets, sqlite3, sys
assert sys.version_info >= (3, 9), f"Python >= 3.9 required, got {sys.version}"
conn = sqlite3.connect(":memory:")
try:
    row = conn.execute("PRAGMA integrity_check").fetchone()
    assert row and str(row[0]).lower() == "ok"
finally:
    conn.close()
assert len(hashlib.pbkdf2_hmac("sha256", b"pw", b"salt", 1, dklen=32)) == 32
assert len(secrets.token_bytes(16)) == 16
print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
PYEOF
)"; then
    PY_VERSION="$PY_VER_OUT"
    record_check "python_environment" "true" "OS=${DETECTED_OS} (${DETECTED_ARCH}), Python ${PY_VERSION}, SQLite & PBKDF2 healthy."
else
    PY_VERSION="unknown"
    record_check "python_environment" "false" "Python check failed: ${PY_VER_OUT}"
fi

# ----------------------------------------------------------------------
# Check 2: install.sh --dry-run
# ----------------------------------------------------------------------
FAKE_HOME="${TMP_WORK}/home"
DRY_INSTALL_PREFIX="${TMP_WORK}/install_prefix"
mkdir -p "$FAKE_HOME"
INSTALL_SH="${REPO_ROOT}/docs/install.sh"
if [ ! -f "$INSTALL_SH" ]; then
    INSTALL_SH="${REPO_ROOT}/install.sh"
fi

if [ -f "$INSTALL_SH" ]; then
    INST_OUT=""
    if INST_OUT="$(HOME="$FAKE_HOME" bash "$INSTALL_SH" --dry-run --prefix "$DRY_INSTALL_PREFIX" 2>&1)" && \
       printf '%s' "$INST_OUT" | grep -qi "DRY-RUN" && \
       [ ! -e "$DRY_INSTALL_PREFIX" ]; then
        record_check "install_sh_dry_run" "true" "install.sh --dry-run succeeded (${DETECTED_OS}) with zero files modified."
    else
        record_check "install_sh_dry_run" "false" "install.sh --dry-run failed: ${INST_OUT}"
    fi
else
    record_check "install_sh_dry_run" "false" "install.sh not found in repository."
fi

# ----------------------------------------------------------------------
# Check 3: uninstall.sh --dry-run
# ----------------------------------------------------------------------
SENTINEL_DIR="${TMP_WORK}/uninstall_prefix"
SENTINEL_FILE="${SENTINEL_DIR}/sentinel.txt"
mkdir -p "$SENTINEL_DIR"
printf 'must_remain\n' > "$SENTINEL_FILE"
UNINSTALL_SH="${REPO_ROOT}/docs/uninstall.sh"
if [ ! -f "$UNINSTALL_SH" ]; then
    UNINSTALL_SH="${REPO_ROOT}/uninstall.sh"
fi

if [ -f "$UNINSTALL_SH" ]; then
    UNINST_OUT=""
    if UNINST_OUT="$(HOME="$FAKE_HOME" bash "$UNINSTALL_SH" --dry-run --keep-config --prefix "$SENTINEL_DIR" 2>&1)" && \
       printf '%s' "$UNINST_OUT" | grep -qi "DRY-RUN" && \
       [ -f "$SENTINEL_FILE" ]; then
        record_check "uninstall_sh_dry_run" "true" "uninstall.sh --dry-run previewed paths safely (${DETECTED_OS}) with zero deletions."
    else
        record_check "uninstall_sh_dry_run" "false" "uninstall.sh --dry-run failed: ${UNINST_OUT}"
    fi
else
    record_check "uninstall_sh_dry_run" "false" "uninstall.sh not found in repository."
fi

# ----------------------------------------------------------------------
# Check 4: KeystoneLock (600k PBKDF2-HMAC-SHA256 + RFC 5869 HKDF + Tamper)
# ----------------------------------------------------------------------
CIPHER_OUT=""
if CIPHER_OUT="$(MW_REPO_ROOT="$REPO_ROOT" PYTHONDONTWRITEBYTECODE=1 "$PYTHON_BIN" -B - <<'PYEOF' 2>&1
import os, sys, tempfile
sys.path.insert(0, os.environ["MW_REPO_ROOT"])
from multi_writer.core.vault_privacy import (
    ProjectPasswordGate,
    ProjectVault,
    VaultError,
    derive_domain_subkeys,
    hkdf_sha256,
)

okm = hkdf_sha256(
    bytes([0x0B] * 22),
    42,
    salt=bytes.fromhex("000102030405060708090a0b0c"),
    info=bytes.fromhex("f0f1f2f3f4f5f6f7f8f9"),
)
assert okm.hex() == "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"
assert ProjectVault.PBKDF2_ITERATIONS == 600_000
assert ProjectPasswordGate.PBKDF2_ITERATIONS == 600_000

subkeys = derive_domain_subkeys(b"M" * 32, salt=b"S" * 16)
assert len({subkeys["encryption_key"], subkeys["mac_key"], subkeys["verifier_key"]}) == 3

payload = b"Multi-Writer macOS KeystoneLock Self-Certification Payload"
blob = ProjectVault.encrypt_bytes(payload, "MacCert!StrongPass2026", iterations=600_000)
assert ProjectVault.decrypt_bytes(blob, "MacCert!StrongPass2026") == payload
tampered = bytearray(blob)
tampered[-1] ^= 0x01
rejected = False
try:
    ProjectVault.decrypt_bytes(bytes(tampered), "MacCert!StrongPass2026")
except VaultError:
    rejected = True
assert rejected, "1-bit tamper must fail closed"

with tempfile.TemporaryDirectory() as td:
    assert ProjectPasswordGate.enable_gate(td, "MacGate!2026", iterations=600_000)["ok"]
    raw_gate = open(os.path.join(td, ProjectPasswordGate.GATE_FILENAME), "r", encoding="utf-8").read()
    assert "MacGate!2026" not in raw_gate
    assert ProjectPasswordGate.verify_and_unlock(td, "MacGate!2026")["ok"]
    assert ProjectPasswordGate.disable_gate(td, "MacGate!2026")["ok"]
print("OK")
PYEOF
)"; then
    record_check "ciphergate_600k_pbkdf2_hkdf" "true" "600k PBKDF2 + RFC 5869 HKDF + vault roundtrip & 1-bit tamper check + ProjectPasswordGate passed."
else
    record_check "ciphergate_600k_pbkdf2_hkdf" "false" "KeystoneLock verification failed: ${CIPHER_OUT}"
fi

# ----------------------------------------------------------------------
# Check 5: AnchorWAL WAL Crash-Recovery Test
# ----------------------------------------------------------------------
WAL_OUT=""
if WAL_OUT="$(MW_REPO_ROOT="$REPO_ROOT" PYTHONDONTWRITEBYTECODE=1 "$PYTHON_BIN" -B - <<'PYEOF' 2>&1
import os, sys, tempfile
sys.path.insert(0, os.environ["MW_REPO_ROOT"])
from multi_writer.core.recovery import WalProjectTransaction, WalTransactionError, recover_project_wal

with tempfile.TemporaryDirectory() as td:
    chap = os.path.join(td, "chapter1.md")
    original = "# macOS AnchorWAL Baseline\nExact pre-crash bytes.\n"
    with open(chap, "w", encoding="utf-8") as fh:
        fh.write(original)

    tx = WalProjectTransaction(td, auto_rollback=False)
    tx.stage_write_text("chapter1.md", "# PARTIAL CORRUPT WRITE\n")
    tx.stage_write_text("partial_new.md", "must be deleted on rollback\n")
    crashed = False
    try:
        tx.commit(fail_after_steps=1)
    except WalTransactionError:
        crashed = True
    assert crashed

    rec = recover_project_wal(td)
    assert rec["recovered"] is True and rec["action"] == "rolled_back"
    assert open(chap, "r", encoding="utf-8").read() == original
    assert not os.path.exists(os.path.join(td, "partial_new.md"))
print("OK")
PYEOF
)"; then
    record_check "safeledger_wal_crash_recovery" "true" "AnchorWAL WAL crash injection rolled back bit-for-bit cleanly."
else
    record_check "safeledger_wal_crash_recovery" "false" "AnchorWAL WAL test failed: ${WAL_OUT}"
fi

# ----------------------------------------------------------------------
# Check 6: uninstaller_gui.py --cli --dry-run --json
# ----------------------------------------------------------------------
UNINS_GUI_OUT=""
if UNINS_GUI_OUT="$(HOME="$FAKE_HOME" QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 "$PYTHON_BIN" -B "${REPO_ROOT}/uninstaller_gui.py" --cli --dry-run --json --keep-config --target-dir "$SENTINEL_DIR" 2>&1)" && \
   printf '%s' "$UNINS_GUI_OUT" | "$PYTHON_BIN" -B -c 'import json,sys; d=json.load(sys.stdin); assert d.get("dry_run") is True and isinstance(d.get("plan"), dict)' && \
   [ -f "$SENTINEL_FILE" ]; then
    record_check "uninstaller_gui_cli_dry_run_json" "true" "uninstaller_gui.py --cli --dry-run --json emitted valid JSON with zero deletions."
else
    record_check "uninstaller_gui_cli_dry_run_json" "false" "uninstaller_gui.py failed: ${UNINS_GUI_OUT}"
fi

# ----------------------------------------------------------------------
# Assemble Deterministic JSON Report & Exit Status
# ----------------------------------------------------------------------
"$PYTHON_BIN" -B - "$RESULTS_NDJSON" "$REPORT_PATH" "$DETECTED_OS" "$DETECTED_ARCH" "$PY_VERSION" <<'PYEOF'
import datetime, json, os, sys

ndjson_path, report_path, detected_os, detected_arch, py_ver = sys.argv[1:6]
checks = []
with open(ndjson_path, "r", encoding="utf-8") as fh:
    for line in fh:
        line = line.strip()
        if line:
            checks.append(json.loads(line))

passed_count = sum(1 for c in checks if c.get("passed"))
failed_count = sum(1 for c in checks if not c.get("passed"))
overall_passed = (failed_count == 0 and passed_count > 0)

report = {
    "tool": "Multi-Writer macOS Self-Certification Verifier",
    "platform": detected_os,
    "architecture": detected_arch,
    "python_version": py_ver,
    "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "overall_passed": overall_passed,
    "passed_count": passed_count,
    "failed_count": failed_count,
    "checks": checks,
}

out_dir = os.path.dirname(os.path.abspath(report_path))
if out_dir:
    os.makedirs(out_dir, exist_ok=True)
with open(report_path, "w", encoding="utf-8") as fh:
    json.dump(report, fh, indent=2, sort_keys=True)
    fh.write("\n")

print("")
print(f"macOS Self-Certification Report written to: {report_path}")
print(f"Summary: {passed_count} passed, {failed_count} failed (overall_passed={overall_passed})")
sys.exit(0 if overall_passed else 1)
PYEOF
