#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: Local CI Workflow Runner via nektos/act (Rootless)
# ==============================================================================
# Script:       scripts/run_ci_act.sh
# Layer / Role: Local CI & Verification — HealthBeacon
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, nektos/act, rootless Podman socket (preferred) or Docker
#
# Purpose:
#   Executes `.github/workflows/ci.yml` locally using `nektos/act` over a
#   rootless Podman or Docker Unix socket so CI jobs can be validated offline
#   or without consuming cloud CI minutes.
#
# Security & Rootless Invariants:
#   - Prefers rootless user-space Podman sockets (`$XDG_RUNTIME_DIR/podman/podman.sock`)
#     and never requests elevated host privileges.
#   - `--dry-run` prints the resolved `DOCKER_HOST` and `act` invocation cleanly
#     without launching containers.
#
# Key Exports / Entrypoints:
#   - CLI flags: `--job <name>`, `--event <push|workflow_dispatch>`,
#                `--platform <image>`, `--socket <path>`, `--dry-run`, `-h|--help`
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
WORKFLOW_FILE=".github/workflows/ci.yml"

JOB_NAME=""
EVENT_NAME="push"
PLATFORM_IMAGE="${MW_ACT_IMAGE:-catthehacker/ubuntu:act-24.04}"
EXPLICIT_SOCKET=""
DRY_RUN=0

usage() {
    cat <<'EOF'
Multi-Writer — Local GitHub Actions Runner via nektos/act (Rootless Podman / Docker)

Usage:
  scripts/run_ci_act.sh [options]

Options:
  --job <job_name>              Run a specific job from .github/workflows/ci.yml
                                (e.g. unit-and-parity-matrix, pyside6-gui-smoke,
                                 performance-and-memory-gate, security-sast-and-audit)
  --event <push|workflow_dispatch>
                                GitHub Actions event trigger to simulate (default: push)
  --platform <image>            Runner image for ubuntu-latest
                                (default: catthehacker/ubuntu:act-24.04)
  --socket <path>               Explicit Unix socket path for Podman or Docker daemon
  --dry-run                     Print resolved DOCKER_HOST and `act` command, then exit 0
  -h, --help                    Show this help message and exit

Why `act` needs Podman/Docker (vs. Apptainer):
  - `nektos/act` communicates with a Docker-compatible daemon over a Unix socket
    (`$XDG_RUNTIME_DIR/podman/podman.sock` for rootless Podman or `/var/run/docker.sock`
    for Docker). It CANNOT talk directly to Apptainer.
  - On HPC / Linux clusters without a running Podman or Docker daemon socket, use
    the zero-daemon rootless Apptainer runner instead:
      scripts/run_ci_apptainer.sh --sif multiwriter-ci.sif --mode full

Enabling Rootless Podman Socket:
  Option A (systemd user service):
      systemctl --user enable --now podman.socket
  Option B (foreground/background session socket without systemd):
      podman system service --time=0 "unix://${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/podman/podman.sock" &

Examples:
  scripts/run_ci_act.sh --job unit-and-parity-matrix --event push
  scripts/run_ci_act.sh --job security-sast-and-audit --event workflow_dispatch --dry-run
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --job)
            if [ $# -lt 2 ]; then
                echo "ERROR: --job requires a workflow job name." >&2
                exit 2
            fi
            JOB_NAME="$2"
            shift 2
            ;;
        --job=*)
            JOB_NAME="${1#*=}"
            shift
            ;;
        --event)
            if [ $# -lt 2 ]; then
                echo "ERROR: --event requires 'push' or 'workflow_dispatch'." >&2
                exit 2
            fi
            EVENT_NAME="$2"
            shift 2
            ;;
        --event=*)
            EVENT_NAME="${1#*=}"
            shift
            ;;
        --platform)
            if [ $# -lt 2 ]; then
                echo "ERROR: --platform requires a container image reference." >&2
                exit 2
            fi
            PLATFORM_IMAGE="$2"
            shift 2
            ;;
        --platform=*)
            PLATFORM_IMAGE="${1#*=}"
            shift
            ;;
        --socket)
            if [ $# -lt 2 ]; then
                echo "ERROR: --socket requires a Unix socket path." >&2
                exit 2
            fi
            EXPLICIT_SOCKET="$2"
            shift 2
            ;;
        --socket=*)
            EXPLICIT_SOCKET="${1#*=}"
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
            echo "Run 'scripts/run_ci_act.sh --help' for usage." >&2
            exit 2
            ;;
    esac
done

case "$EVENT_NAME" in
    push|workflow_dispatch|pull_request)
        ;;
    *)
        echo "ERROR: Invalid --event '${EVENT_NAME}'. Expected 'push' or 'workflow_dispatch'." >&2
        exit 2
        ;;
esac

if [ ! -f "${REPO_ROOT}/${WORKFLOW_FILE}" ]; then
    echo "ERROR: Workflow file not found: ${REPO_ROOT}/${WORKFLOW_FILE}" >&2
    exit 1
fi

UID_NUM="$(id -u)"
RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID_NUM}}"
PODMAN_USER_SOCK="${RUNTIME_DIR}/podman/podman.sock"
DOCKER_USER_SOCK="${RUNTIME_DIR}/docker.sock"

RESOLVED_DOCKER_HOST=""
SOCKET_SOURCE=""

if [ -n "$EXPLICIT_SOCKET" ]; then
    RESOLVED_DOCKER_HOST="unix://${EXPLICIT_SOCKET}"
    SOCKET_SOURCE="explicit (--socket)"
elif [ -n "${DOCKER_HOST:-}" ]; then
    RESOLVED_DOCKER_HOST="$DOCKER_HOST"
    SOCKET_SOURCE="environment (DOCKER_HOST)"
elif [ -S "$PODMAN_USER_SOCK" ]; then
    RESOLVED_DOCKER_HOST="unix://${PODMAN_USER_SOCK}"
    SOCKET_SOURCE="rootless Podman (${PODMAN_USER_SOCK})"
elif [ -S "/run/podman/podman.sock" ]; then
    RESOLVED_DOCKER_HOST="unix:///run/podman/podman.sock"
    SOCKET_SOURCE="system Podman (/run/podman/podman.sock)"
elif [ -S "/var/run/docker.sock" ]; then
    RESOLVED_DOCKER_HOST="unix:///var/run/docker.sock"
    SOCKET_SOURCE="Docker daemon (/var/run/docker.sock)"
elif [ -S "$DOCKER_USER_SOCK" ]; then
    RESOLVED_DOCKER_HOST="unix://${DOCKER_USER_SOCK}"
    SOCKET_SOURCE="rootless Docker (${DOCKER_USER_SOCK})"
fi

if [ -z "$RESOLVED_DOCKER_HOST" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        RESOLVED_DOCKER_HOST="unix://${PODMAN_USER_SOCK}"
        SOCKET_SOURCE="rootless Podman (not active yet; enable before running)"
    else
        echo "ERROR: No active rootless Podman or Docker daemon socket detected." >&2
        echo "Checked:" >&2
        echo "  - ${PODMAN_USER_SOCK}" >&2
        echo "  - /run/podman/podman.sock" >&2
        echo "  - /var/run/docker.sock" >&2
        echo "  - ${DOCKER_USER_SOCK}" >&2
        echo "" >&2
        echo "Enable rootless Podman socket with ONE of:" >&2
        echo "  systemctl --user enable --now podman.socket" >&2
        echo "  podman system service --time=0 \"unix://${PODMAN_USER_SOCK}\" &" >&2
        echo "" >&2
        echo "Or run zero-daemon CI via Apptainer instead:" >&2
        echo "  scripts/run_ci_apptainer.sh --sif multiwriter-ci.sif --mode full" >&2
        exit 1
    fi
fi

ACT_BIN=""
if command -v act >/dev/null 2>&1; then
    ACT_BIN="$(command -v act)"
elif [ "$DRY_RUN" -eq 1 ]; then
    ACT_BIN="act"
else
    echo "ERROR: 'act' (nektos/act) was not found on PATH." >&2
    echo "Install nektos/act from https://github.com/nektos/act, or run zero-daemon CI with:" >&2
    echo "  scripts/run_ci_apptainer.sh --sif multiwriter-ci.sif --mode full" >&2
    exit 1
fi

ACT_CMD=(
    "$ACT_BIN"
    "$EVENT_NAME"
    -W "$WORKFLOW_FILE"
    -P "ubuntu-latest=${PLATFORM_IMAGE}"
    --container-daemon-socket -
)

if [ -n "$JOB_NAME" ]; then
    ACT_CMD+=(-j "$JOB_NAME")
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

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] Socket source: ${SOCKET_SOURCE}"
    echo "[dry-run] Working directory: ${REPO_ROOT}"
    echo "[dry-run] Resolved command:"
    printf 'DOCKER_HOST=%q ' "$RESOLVED_DOCKER_HOST"
    print_cmd "${ACT_CMD[@]}"
    exit 0
fi

cd "$REPO_ROOT"
echo "=== Running GitHub Actions locally via act (${SOCKET_SOURCE}) ==="
export DOCKER_HOST="$RESOLVED_DOCKER_HOST"
exec "${ACT_CMD[@]}"
