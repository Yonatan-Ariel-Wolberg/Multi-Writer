#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — DeltaTrace & HealthBeacon: Opt-In Git Pre-Push Local CI Hook Installer
# ==============================================================================
# Script:       scripts/install_git_hooks.sh
# Layer / Role: Local CI & Operations — DeltaTrace / HealthBeacon
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, git, scripts/run_local_ci.sh
#
# Purpose:
#   Installs or cleanly uninstalls an opt-in `.git/hooks/pre-push` hook that
#   invokes `scripts/run_local_ci.sh --quick` (or `--full`) prior to `git push`
#   to verify lockfile, syntax, mirror parity, and regression suites locally.
#
# Security & Rootless Invariants:
#   - Strictly rootless inside the target `.git/hooks/` directory.
#   - Identifies its own managed hook via `# multi-writer-local-ci-hook` and
#     NEVER silently overwrites or deletes an unrelated user hook unless
#     `--force` is explicitly provided; `--dry-run` performs zero writes.
#
# Key Exports / Entrypoints:
#   - CLI flags: `--quick`, `--full`, `--repo <path>`, `--uninstall`,
#                `--force`, `--dry-run`, `-h|--help`
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
HOOK_MARKER="# multi-writer-local-ci-hook"

TARGET_REPO="$DEFAULT_REPO_ROOT"
HOOK_MODE="quick"
UNINSTALL=0
FORCE=0
DRY_RUN=0

usage() {
    cat <<'EOF'
Multi-Writer — Opt-In Git Pre-Push Local CI Hook Installer

Usage:
  scripts/install_git_hooks.sh [options]

Options:
  --repo <dir>                  Target Git repository directory (default: Multi-Writer repo root)
  --mode <quick|full>           Local CI hook mode (default: quick -> passes --quick)
  --quick                       Shorthand for --mode quick
  --full                        Shorthand for --mode full
  --uninstall                   Remove the Multi-Writer pre-push hook safely
  --force                       Allow overwriting or removing an unrelated custom pre-push hook
  --dry-run                     Show what would be changed and exit 0 without modifying hooks
  -h, --help                    Show this help message and exit

Safety Guarantees:
  - Identifies its own hook via marker `# multi-writer-local-ci-hook`.
  - Refuses to clobber or delete a custom/foreign `.git/hooks/pre-push` unless `--force` is passed.
  - Inside the installed hook, set `SKIP_LOCAL_CI=1 git push` (or `git push --no-verify`)
    for emergency bypasses.

Examples:
  scripts/install_git_hooks.sh
  scripts/install_git_hooks.sh --repo /path/to/repo --mode full
  scripts/install_git_hooks.sh --repo /path/to/repo --uninstall
  scripts/install_git_hooks.sh --dry-run
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --repo)
            if [ $# -lt 2 ]; then
                echo "ERROR: --repo requires a directory path." >&2
                exit 2
            fi
            TARGET_REPO="$2"
            shift 2
            ;;
        --repo=*)
            TARGET_REPO="${1#*=}"
            shift
            ;;
        --mode)
            if [ $# -lt 2 ]; then
                echo "ERROR: --mode requires 'quick' or 'full'." >&2
                exit 2
            fi
            HOOK_MODE="$2"
            shift 2
            ;;
        --mode=*)
            HOOK_MODE="${1#*=}"
            shift
            ;;
        --quick)
            HOOK_MODE="quick"
            shift
            ;;
        --full)
            HOOK_MODE="full"
            shift
            ;;
        --uninstall)
            UNINSTALL=1
            shift
            ;;
        --force)
            FORCE=1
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
            echo "Run 'scripts/install_git_hooks.sh --help' for usage." >&2
            exit 2
            ;;
    esac
done

case "$HOOK_MODE" in
    quick|full)
        ;;
    *)
        echo "ERROR: Invalid --mode '${HOOK_MODE}'. Expected 'quick' or 'full'." >&2
        exit 2
        ;;
esac

if [ ! -d "$TARGET_REPO" ]; then
    echo "ERROR: Target repository directory does not exist: ${TARGET_REPO}" >&2
    exit 1
fi

TARGET_REPO="$(cd "$TARGET_REPO" && pwd)"

resolve_hooks_dir() {
    local repo_dir="$1"
    if command -v git >/dev/null 2>&1; then
        local git_hooks_rel
        if git_hooks_rel="$(git -C "$repo_dir" rev-parse --git-path hooks 2>/dev/null)"; then
            if [[ "$git_hooks_rel" == /* ]]; then
                echo "$git_hooks_rel"
            else
                echo "${repo_dir}/${git_hooks_rel}"
            fi
            return 0
        fi
    fi
    if [ -d "${repo_dir}/.git" ]; then
        echo "${repo_dir}/.git/hooks"
        return 0
    fi
    return 1
}

if ! HOOKS_DIR="$(resolve_hooks_dir "$TARGET_REPO")"; then
    echo "ERROR: '${TARGET_REPO}' is not a Git repository (no .git directory found)." >&2
    exit 1
fi

HOOK_PATH="${HOOKS_DIR}/pre-push"

is_managed_hook() {
    local path="$1"
    [ -f "$path" ] && grep -Fq "$HOOK_MARKER" "$path"
}

if [ "$UNINSTALL" -eq 1 ]; then
    if [ ! -e "$HOOK_PATH" ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[dry-run] No pre-push hook found at ${HOOK_PATH}; nothing to uninstall."
        else
            echo "No pre-push hook found at ${HOOK_PATH}; nothing to uninstall."
        fi
        exit 0
    fi

    if ! is_managed_hook "$HOOK_PATH" && [ "$FORCE" -ne 1 ]; then
        echo "ERROR: Refusing to remove unrelated custom pre-push hook at ${HOOK_PATH}." >&2
        echo "Expected marker '${HOOK_MARKER}' was not found. Pass --force to remove anyway." >&2
        exit 1
    fi

    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] Would remove pre-push hook: ${HOOK_PATH}"
        exit 0
    fi

    rm -f "$HOOK_PATH"
    echo "Removed pre-push hook: ${HOOK_PATH}"
    exit 0
fi

# Install path
if [ -e "$HOOK_PATH" ] && ! is_managed_hook "$HOOK_PATH" && [ "$FORCE" -ne 1 ]; then
    echo "ERROR: Refusing to overwrite existing custom pre-push hook at ${HOOK_PATH}." >&2
    echo "Marker '${HOOK_MARKER}' was not found. Re-run with --force to replace it." >&2
    exit 1
fi

CI_ARGS=" --full"
if [ "$HOOK_MODE" = "quick" ]; then
    CI_ARGS=" --quick"
fi

if [ "$DRY_RUN" -eq 1 ]; then
    if [ -e "$HOOK_PATH" ]; then
        echo "[dry-run] Would update pre-push hook at ${HOOK_PATH} (mode=${HOOK_MODE}, force=${FORCE})"
    else
        echo "[dry-run] Would install pre-push hook at ${HOOK_PATH} (mode=${HOOK_MODE})"
    fi
    echo "[dry-run] Hook command: bash \"\$REPO_ROOT/scripts/run_local_ci.sh\"${CI_ARGS}"
    exit 0
fi

mkdir -p "$HOOKS_DIR"

cat > "$HOOK_PATH" <<EOF
#!/usr/bin/env bash
${HOOK_MARKER}
# Installed by scripts/install_git_hooks.sh (mode=${HOOK_MODE})
# Bypass once with: SKIP_LOCAL_CI=1 git push  (or: git push --no-verify)
set -euo pipefail

if [ "\${SKIP_LOCAL_CI:-0}" = "1" ]; then
    echo "[multi-writer pre-push] SKIP_LOCAL_CI=1 set; skipping local CI."
    exit 0
fi

REPO_ROOT="\$(git rev-parse --show-toplevel)"
LOCAL_CI="\${REPO_ROOT}/scripts/run_local_ci.sh"

if [ ! -f "\$LOCAL_CI" ]; then
    echo "ERROR: [multi-writer pre-push] Missing local CI script: \${LOCAL_CI}" >&2
    exit 1
fi

echo "=== [multi-writer pre-push] Running local CI (mode=${HOOK_MODE}) ==="
bash "\$LOCAL_CI"${CI_ARGS}
EOF

chmod +x "$HOOK_PATH"
echo "Installed Multi-Writer pre-push hook at ${HOOK_PATH} (mode=${HOOK_MODE})."
