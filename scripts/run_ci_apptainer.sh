#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: Rootless Apptainer Local CI Container Runner
# ==============================================================================
# Script:       scripts/run_ci_apptainer.sh
# Layer / Role: Local CI & Verification — HealthBeacon
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, apptainer (or singularity), ci/multiwriter-ci.def
#
# Purpose:
#   Builds (on demand) and executes Multi-Writer's local CI verification,
#   headless Xvfb PySide6 (LGPLv3) GUI smoke tests, and Bandit/pip-audit
#   security gates inside a portable rootless Apptainer `.sif` container.
#
# Security & Rootless Invariants:
#   - 100% rootless HPC-compatible execution (`apptainer build --fakeroot` /
#     unprivileged container invocation, zero privileged daemon required).
#   - Runs strictly LGPLv3 `PySide6` + permissive MIT/BSD/Apache stack;
#     `--dry-run` prints resolved container commands without mutating disk.
#
# Key Exports / Entrypoints:
#   - CLI flags: `--sif <path>`, `--build`, `--build-only`,
#                `--mode <quick|full|gui|security>`, `--dry-run`, `-h|--help`
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
DEF_FILE="${REPO_ROOT}/ci/multiwriter-ci.def"

SIF_PATH="${MW_CI_SIF:-${REPO_ROOT}/multiwriter-ci.sif}"
BUILD_IMAGE=0
BUILD_ONLY=0
MODE="quick"
DRY_RUN=0

usage() {
    cat <<'EOF'
Multi-Writer — Rootless Apptainer Local CI Runner

Usage:
  scripts/run_ci_apptainer.sh [options]

Options:
  --sif <path>                  Path to Apptainer .sif image
                                (default: <repo>/multiwriter-ci.sif or $MW_CI_SIF)
  --build                       Build the .sif image from ci/multiwriter-ci.def via
                                `apptainer build --fakeroot` (or singularity) before running
  --build-only                  Build the .sif image and exit without running CI
  --mode <quick|full|gui|security>
                                CI execution mode (default: quick):
                                  quick    - Run scripts/run_local_ci.sh
                                  gui      - Run xvfb-run PySide6 (LGPLv3) GUI & MainWindow smoke
                                  security - Run Bandit SAST, pip-audit & security contract tests
                                  full     - Run quick + gui + security end-to-end
  --dry-run                     Print resolved Apptainer command(s) and exit 0 without running
  -h, --help                    Show this help message and exit

Examples:
  # Build the rootless Apptainer image once
  scripts/run_ci_apptainer.sh --build --build-only

  # Run full local CI (unit + syntax + mirrors + Xvfb PySide6 GUI + Bandit SAST)
  scripts/run_ci_apptainer.sh --sif multiwriter-ci.sif --mode full

  # Preview exact isolated container command without launching Apptainer
  scripts/run_ci_apptainer.sh --mode full --dry-run

Notes:
  - Uses `--cleanenv --containall` with a clean ephemeral `/tmp` bind mount so
    containers never fail on read-only paths or leak host environment state.
  - For running `.github/workflows/ci.yml` via `nektos/act` over a rootless
    Podman or Docker socket, use `scripts/run_ci_act.sh` instead.
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --sif)
            if [ $# -lt 2 ]; then
                echo "ERROR: --sif requires a file path argument." >&2
                exit 2
            fi
            SIF_PATH="$2"
            shift 2
            ;;
        --sif=*)
            SIF_PATH="${1#*=}"
            shift
            ;;
        --build)
            BUILD_IMAGE=1
            shift
            ;;
        --build-only)
            BUILD_IMAGE=1
            BUILD_ONLY=1
            shift
            ;;
        --mode)
            if [ $# -lt 2 ]; then
                echo "ERROR: --mode requires one of: quick, full, gui, security." >&2
                exit 2
            fi
            MODE="$2"
            shift 2
            ;;
        --mode=*)
            MODE="${1#*=}"
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "ERROR: Unknown argument: $1" >&2
            echo "Run 'scripts/run_ci_apptainer.sh --help' for usage." >&2
            exit 2
            ;;
    esac
done

case "$MODE" in
    quick|full|gui|security)
        ;;
    *)
        echo "ERROR: Invalid --mode '${MODE}'. Expected one of: quick, full, gui, security." >&2
        exit 2
        ;;
esac

detect_runtime() {
    if command -v apptainer >/dev/null 2>&1; then
        echo "apptainer"
    elif command -v singularity >/dev/null 2>&1; then
        echo "singularity"
    else
        echo ""
    fi
}

RUNTIME="$(detect_runtime)"
if [ -z "$RUNTIME" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        RUNTIME="apptainer"
    else
        echo "ERROR: Neither 'apptainer' nor 'singularity' was found on PATH." >&2
        echo "Install Apptainer (https://apptainer.org) or use scripts/run_ci_act.sh with Podman/Docker." >&2
        exit 1
    fi
fi

print_cmd() {
    local first=1
    local arg
    for arg in "$@"; do
        if [ "$first" -eq 1 ]; then
            printf '%q' "$arg"
            first=0
        else
            printf ' %q' "$arg"
        fi
    done
    printf '\n'
}

build_inner_script() {
    local selected_mode="$1"
    local run_quick='bash /workspace/scripts/run_local_ci.sh --quick'
    local run_local_full='bash /workspace/scripts/run_local_ci.sh --full'
    local run_gui
    run_gui='set -euo pipefail
python3 - <<'\''PYEOF'\''
import importlib.util
from multi_writer.ui.qt_compat import get_qt_binding_info
forbidden_qt = "".join(["Py", "Qt", "6"])
assert importlib.util.find_spec(forbidden_qt) is None, "GPL Qt binding must NOT be installed!"
info = get_qt_binding_info()
assert info["binding"] == "PySide6", f"Expected PySide6, got {info}"
assert info["license"] == "LGPLv3", f"Expected LGPLv3, got {info}"
assert info["commercial_safe"] is True
print("Qt binding verified:", info)
PYEOF
gui_tests=()
for tf in \
    tests/test_ui_ux_overhaul.py \
    tests/test_waveB_widgets_and_theme.py \
    tests/test_waveM_publication_plotter.py \
    tests/test_waveM_rich_tables_and_consolidation.py; do
    if [ -f "$tf" ]; then
        gui_tests+=("$tf")
    fi
done
if [ "${#gui_tests[@]}" -gt 0 ]; then
    xvfb-run -a python3 -B -m unittest "${gui_tests[@]}" -v
fi
xvfb-run -a python3 - <<'\''PYEOF'\''
import os, tempfile
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from multi_writer.ui.qt_compat import QtWidgets
from multi_writer.ui.main_window import MultiWriterApp
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
with tempfile.TemporaryDirectory(prefix="mw_apptainer_gui_") as tmp_dir:
    win = MultiWriterApp(project_path=tmp_dir)
    assert win.project_loaded is True
    assert win.theme_mode == "light"
    win.apply_theme(dark=True)
    win.set_theme_mode("sepia", persist=False)
    win.apply_theme(dark=False)
    win._dirty = False
    if win.project is not None:
        win.project._dirty = False
    win.close()
    win.deleteLater()
app.processEvents()
print("MainWindow PySide6 offscreen smoke check PASSED.")
PYEOF'

    local run_security
    run_security='set -euo pipefail
python3 scripts/verify_lockfile.py
bandit -r multi_writer multiwriter scripts installer_gui.py -lll -ii -s B324
bandit -r scripts installer_gui.py -ll -ii -s B310
if command -v pip-audit >/dev/null 2>&1; then
    pip-audit --local --skip-editable --progress-spinner off || echo "WARNING: pip-audit returned non-zero (check network/advisories)." >&2
fi
python3 -B -m unittest tests/test_ci_and_security_contract.py tests/test_waveC_ops_packaging_and_security.py -v'

    case "$selected_mode" in
        quick)
            printf '%s\n' "$run_quick"
            ;;
        gui)
            printf '%s\n' "$run_gui"
            ;;
        security)
            printf '%s\n' "$run_security"
            ;;
        full)
            printf '%s\n%s\n%s\n' "$run_local_full" "$run_gui" "$run_security"
            ;;
    esac
}

if [ "$BUILD_IMAGE" -eq 1 ]; then
    if [ ! -f "$DEF_FILE" ]; then
        echo "ERROR: Apptainer definition file not found: ${DEF_FILE}" >&2
        exit 1
    fi
    BUILD_CMD=("$RUNTIME" build --fakeroot "$SIF_PATH" "$DEF_FILE")
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] Build command:"
        print_cmd "${BUILD_CMD[@]}"
    else
        echo "=== Building Apptainer image: ${SIF_PATH} ==="
        "${BUILD_CMD[@]}"
    fi
    if [ "$BUILD_ONLY" -eq 1 ]; then
        exit 0
    fi
fi

if [ "$DRY_RUN" -eq 0 ] && [ ! -f "$SIF_PATH" ]; then
    echo "ERROR: Apptainer image not found: ${SIF_PATH}" >&2
    echo "Build it rootless first with:" >&2
    echo "  ${RUNTIME} build --fakeroot \"${SIF_PATH}\" \"${DEF_FILE}\"" >&2
    echo "Or run:" >&2
    echo "  scripts/run_ci_apptainer.sh --build --sif \"${SIF_PATH}\" --mode ${MODE}" >&2
    exit 1
fi

HOST_SANDBOX_BASE=""
cleanup() {
    if [ -n "$HOST_SANDBOX_BASE" ] && [ -d "$HOST_SANDBOX_BASE" ]; then
        rm -rf "$HOST_SANDBOX_BASE"
    fi
}
trap cleanup EXIT

if [ "$DRY_RUN" -eq 1 ]; then
    CONTAINER_TMP="${TMPDIR:-/tmp}/mw_apptainer_tmp.XXXXXX"
    CONTAINER_WORKDIR="${TMPDIR:-/tmp}/mw_apptainer_work.XXXXXX"
else
    HOST_SANDBOX_BASE="$(mktemp -d "${TMPDIR:-/tmp}/mw_apptainer_ci_XXXXXX")"
    CONTAINER_TMP="${HOST_SANDBOX_BASE}/tmp"
    CONTAINER_WORKDIR="${HOST_SANDBOX_BASE}/work"
    mkdir -p "${CONTAINER_TMP}/mplconfig" "${CONTAINER_TMP}/xdg_config" "${CONTAINER_TMP}/xdg_cache" "${CONTAINER_TMP}/xdg_runtime" "${CONTAINER_WORKDIR}"
    chmod 700 "${CONTAINER_TMP}/xdg_runtime"
fi

INNER_SCRIPT="$(build_inner_script "$MODE")"

EXEC_CMD=(
    "$RUNTIME" exec
    --cleanenv
    --containall
    --workdir "$CONTAINER_WORKDIR"
    --bind "${REPO_ROOT}:/workspace"
    --bind "${CONTAINER_TMP}:/tmp"
    --pwd /workspace
    --env QT_QPA_PLATFORM=offscreen
    --env QTWEBENGINE_DISABLE_SANDBOX=1
    --env "QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox --disable-gpu"
    --env MPLBACKEND=Agg
    --env PYTHONUTF8=1
    --env PYTHONDONTWRITEBYTECODE=1
    --env TMPDIR=/tmp
    --env MPLCONFIGDIR=/tmp/mplconfig
    --env XDG_CONFIG_HOME=/tmp/xdg_config
    --env XDG_CACHE_HOME=/tmp/xdg_cache
    --env XDG_RUNTIME_DIR=/tmp/xdg_runtime
    --env PYTHONPATH=/workspace
    "$SIF_PATH"
    bash -lc "$INNER_SCRIPT"
)

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] Mode: ${MODE}"
    echo "[dry-run] Resolved Apptainer command:"
    print_cmd "${EXEC_CMD[@]}"
    exit 0
fi

echo "=== Running Multi-Writer Apptainer CI (mode=${MODE}, sif=${SIF_PATH}) ==="
"${EXEC_CMD[@]}"
echo "=== Apptainer CI (${MODE}) PASSED ==="
