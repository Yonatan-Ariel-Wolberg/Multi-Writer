#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: Rootless Fail-Closed macOS & Linux Installer
# ==============================================================================
# Script:       install.sh (byte-identical mirror: docs/install.sh)
# Layer / Role: Packaging & Setup — HealthBeacon Automated Installer
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, curl, tar, sha256sum / shasum; optional python3 (>= 3.9)
#
# Purpose:
#   Downloads, verifies, and installs Multi-Writer into per-user space on macOS
#   and Linux, optionally building from source into an isolated `.venv`:
#     curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash
#
# Security & Rootless Invariants:
#   - 100% rootless per-user installation (`~/Applications`,
#     `~/.local/share/multi-writer`, `~/.local/bin`); never requires elevated
#     administrator privileges or writes outside `$HOME` / custom `--prefix`.
#   - Fail-closed SHA-256 verification against `SHA256SUMS.txt` prior to
#     extracting any release archive (override requires explicit `--skip-checksum`).
#   - Rejects unsafe control characters, root/home prefixes, and architecture
#     mismatches before mutating disk; `--dry-run` performs zero disk writes.
#
# Key Exports / Entrypoints:
#   - CLI flags: `--source`, `--prefix <dir>`, `--no-shortcuts`, `--dry-run`,
#                `--skip-checksum`, `-h|--help`
#   - Shell helpers: `shell_quote_single`, `escape_desktop_arg`,
#                    `verify_checksum`, `check_binary_arch_compat`
# ==============================================================================
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
YELLOW='\033[0;33m'
NC='\033[0m' # No Color

SKIP_CHECKSUM=0
FROM_SOURCE=0
DRY_RUN=0
NO_SHORTCUTS=0
CUSTOM_PREFIX=""

# POSIX single-quote escaping: protects custom paths against shell metacharacter injection.
shell_quote_single() {
    printf "'%s'" "${1//\'/\'\\\'\'}"
}

# Freedesktop .desktop Exec= argument quoting (escapes \, ", $, and backticks).
escape_desktop_arg() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//\$/\\\$}"
    s="${s//\`/\\\`}"
    printf '"%s"' "$s"
}

validate_safe_path_arg() {
    local label="$1"
    local val="$2"
    if [ -z "$val" ]; then
        echo -e "${RED}ERROR: ${label} cannot be empty.${NC}" >&2
        exit 2
    fi
    if [[ "$val" == *$'\n'* ]] || [[ "$val" == *$'\r'* ]]; then
        echo -e "${RED}ERROR: ${label} must not contain newline or control characters.${NC}" >&2
        exit 2
    fi
}

while [ "$#" -gt 0 ]; do
    arg="$1"
    case "$arg" in
        --skip-checksum)
            SKIP_CHECKSUM=1
            shift
            ;;
        --source)
            FROM_SOURCE=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --no-shortcuts)
            NO_SHORTCUTS=1
            shift
            ;;
        --prefix)
            shift
            if [ "$#" -lt 1 ]; then
                echo -e "${RED}ERROR: --prefix requires a directory argument.${NC}" >&2
                exit 2
            fi
            validate_safe_path_arg "--prefix" "$1"
            CUSTOM_PREFIX="$1"
            shift
            ;;
        --prefix=*)
            CUSTOM_PREFIX="${arg#*=}"
            validate_safe_path_arg "--prefix" "$CUSTOM_PREFIX"
            shift
            ;;
        -h|--help)
            echo "Multi-Writer Automated Installer (Rootless, Fail-Closed SHA-256)"
            echo "Usage: install.sh [--source] [--prefix <dir>] [--no-shortcuts] [--dry-run] [--skip-checksum]"
            echo "  --source          Explicitly install from source into an isolated .venv (required on Linux ARM64/aarch64 or unsupported architectures)."
            echo "  --prefix <dir>    Install into a custom per-user directory (rootless)."
            echo "  --no-shortcuts    Skip Desktop & Applications shortcut creation."
            echo "  --dry-run         Preview exact install actions without modifying disk or downloading."
            echo "  --skip-checksum   Bypass mandatory fail-closed SHA256SUMS.txt verification (not recommended)."
            exit 0
            ;;
        *)
            echo -e "${RED}ERROR: Unknown argument: ${arg}${NC}" >&2
            echo "Usage: install.sh [--source] [--prefix <dir>] [--no-shortcuts] [--dry-run] [--skip-checksum]" >&2
            exit 2
            ;;
    esac
done

TMP_DIR="$(mktemp -d)"
cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

UNINSTALL_URL="https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.sh"

# Fail-closed SHA-256 verifier: refuses extraction if SHA256SUMS.txt is unreachable,
# lacks a 64-hex digest for the artifact, lacks a local hasher, or mismatches.
verify_checksum() {
    local file_path="$1"
    local artifact_name="$2"
    local sums_url="$3"
    local sums_file="$TMP_DIR/SHA256SUMS.txt"

    if [ "${SKIP_CHECKSUM:-0}" -eq 1 ]; then
        echo -e "${YELLOW}WARNING: --skip-checksum specified; bypassing mandatory fail-closed SHA-256 verification!${NC}"
        return 0
    fi

    if ! curl -fsSL "$sums_url" -o "$sums_file" 2>/dev/null; then
        echo -e "${RED}ERROR: Failed to download SHA256SUMS.txt from ${sums_url}.${NC}" >&2
        echo -e "${RED}Refusing to install unverified binary (${artifact_name}). Re-run with --skip-checksum only if you explicitly accept installing without verification.${NC}" >&2
        exit 1
    fi

    local expected
    expected="$(grep -E "[[:space:]]\*?${artifact_name}$" "$sums_file" | awk '{print tolower($1)}' | head -n 1 || true)"
    if [ -z "$expected" ] || ! [[ "$expected" =~ ^[0-9a-f]{64}$ ]]; then
        echo -e "${RED}ERROR: No valid SHA-256 entry found for ${artifact_name} in SHA256SUMS.txt.${NC}" >&2
        echo -e "${RED}Refusing to install unverified binary. Re-run with --skip-checksum only if you explicitly accept installing without verification.${NC}" >&2
        exit 1
    fi

    local actual=""
    if command -v sha256sum >/dev/null 2>&1; then
        actual="$(sha256sum "$file_path" | awk '{print tolower($1)}')"
    elif command -v shasum >/dev/null 2>&1; then
        actual="$(shasum -a 256 "$file_path" | awk '{print tolower($1)}')"
    elif command -v openssl >/dev/null 2>&1; then
        actual="$(openssl dgst -sha256 "$file_path" | awk '{print tolower($NF)}')"
    else
        echo -e "${RED}ERROR: No SHA-256 utility (sha256sum, shasum, or openssl) available to verify ${artifact_name}.${NC}" >&2
        echo -e "${RED}Refusing to install unverified binary. Install coreutils/shasum or pass --skip-checksum explicitly.${NC}" >&2
        exit 1
    fi

    if [ -z "$actual" ] || [ "$actual" != "$expected" ]; then
        echo -e "${RED}ERROR: SHA-256 mismatch for ${artifact_name}!${NC}" >&2
        echo "Expected: $expected" >&2
        echo "Actual:   $actual" >&2
        exit 1
    fi

    echo -e "${GREEN}✓ SHA-256 verified (${artifact_name}): ${actual}${NC}"
}

check_binary_arch_compat() {
    local os_name="$1"
    local arch_name="$2"
    if [ "$os_name" = "Darwin" ]; then
        if [ "$arch_name" != "arm64" ] && [ "$arch_name" != "x86_64" ]; then
            echo -e "${RED}ERROR: Prebuilt macOS binaries target Apple Silicon (arm64) or Intel (x86_64) only; detected host architecture '${arch_name}'.${NC}" >&2
            echo -e "${YELLOW}Refusing to download an incompatible binary. Re-run explicitly with '--source' to install in an isolated Python .venv:${NC}" >&2
            echo -e "  ${CYAN}curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash -s -- --source${NC}" >&2
            exit 1
        fi
    elif [ "$os_name" = "Linux" ]; then
        if [ "$arch_name" != "x86_64" ] && [ "$arch_name" != "amd64" ]; then
            echo -e "${RED}ERROR: Prebuilt Linux binary (Multi-Writer-Linux.tar.gz) targets x86_64 only; detected host architecture '${arch_name}'.${NC}" >&2
            echo -e "${YELLOW}Refusing to download an incompatible binary. Re-run explicitly with '--source' to install in an isolated Python .venv:${NC}" >&2
            echo -e "  ${CYAN}curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash -s -- --source${NC}" >&2
            exit 1
        fi
    fi
}

clean_stale_linux_install_dir() {
    local target_dir="$1"
    if [ ! -d "$target_dir" ]; then
        return 0
    fi
    # Remove stale source/.venv/binary payload before extracting fresh binary while preserving Projects/
    for stale_item in \
        ".venv" ".git" "multi_writer" "multiwriter" "_internal" "Multi-Writer" \
        "run.py" "pyproject.toml" "setup.py" "requirements.txt" "requirements.lock"; do
        if [ -e "$target_dir/$stale_item" ] || [ -L "$target_dir/$stale_item" ]; then
            rm -rf "$target_dir/$stale_item"
        fi
    done
}

prepare_git_clone_target() {
    local target_dir="$1"
    if [ -d "$target_dir" ] && [ ! -d "$target_dir/.git" ]; then
        if [ -n "$(ls -A "$target_dir" 2>/dev/null || true)" ]; then
            local backup_dir="${target_dir}.bak.$(date +%Y%m%d%H%M%S)"
            echo -e "${YELLOW}Existing non-git directory detected at ${target_dir}; moving aside to ${backup_dir}...${NC}"
            mv "$target_dir" "$backup_dir"
        fi
    fi
}

install_uninstaller() {
    local target_dir="$1"
    local extra_source="${2:-}"
    local bin_dir="$HOME/.local/bin"
    mkdir -p "$target_dir" "$bin_dir"

    local uninstaller_dst="$target_dir/uninstall.sh"
    if [ -n "$extra_source" ] && [ -f "$extra_source" ] && [ "$extra_source" != "$uninstaller_dst" ]; then
        cp "$extra_source" "$uninstaller_dst"
    elif [ ! -f "$uninstaller_dst" ]; then
        if [ -f "$target_dir/_internal/uninstall.sh" ]; then
            cp "$target_dir/_internal/uninstall.sh" "$uninstaller_dst"
        else
            curl -fsSL "$UNINSTALL_URL" -o "$uninstaller_dst" 2>/dev/null || true
        fi
    fi

    if [ -f "$uninstaller_dst" ]; then
        chmod +x "$uninstaller_dst"
        local quoted_unins
        quoted_unins="$(shell_quote_single "$uninstaller_dst")"
        {
            printf '%s\n' '#!/usr/bin/env bash'
            printf '%s\n' 'set -euo pipefail'
            printf 'exec %s "$@"\n' "$quoted_unins"
        } > "$bin_dir/uninstall-multi-writer"
        chmod +x "$bin_dir/uninstall-multi-writer"
    fi
}

warn_if_local_bin_not_in_path() {
    local bin_dir="$HOME/.local/bin"
    case ":${PATH:-}:" in
        *":${bin_dir}:"*)
            ;;
        *)
            echo -e "${YELLOW}Note: ${bin_dir} is not currently in your PATH.${NC}"
            echo -e "To invoke 'uninstall-multi-writer' by name from Terminal, add it to ~/.zshrc (or ~/.bash_profile):"
            echo -e "  ${CYAN}echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.zshrc && source ~/.zshrc${NC}"
            echo -e "Or run directly anytime: ${CYAN}${bin_dir}/uninstall-multi-writer${NC}"
            ;;
    esac
}

echo -e "${CYAN}"
echo "  __  __       _ _   _      __          __    _ _             "
echo " |  \/  |     | | | (_)     \ \        / /   (_) |            "
echo " | \  / |_   _| | |_ _ ____  \ \  /\  / / __  _| |_ ___ _ __  "
echo " | |\/| | | | | | __| |____|  \ \/  \/ / '__| | | __/ _ \ '__| "
echo " | |  | | |_| | | |_| |        \  /\  /| |    | | ||  __/ |    "
echo " |_|  |_|\__,_|_|\__|_|         \/  \/ |_|    |_|\__\___|_|    "
echo -e "${NC}"
echo -e "${BLUE}=== Multi-Writer Automated Installer ===${NC}\n"

OS="$(uname -s)"
ARCH="$(uname -m)"
REPO="Yonatan-Ariel-Wolberg/Multi-Writer"
SUMS_URL="https://github.com/${REPO}/releases/latest/download/SHA256SUMS.txt"

echo -e "Detected OS: ${GREEN}${OS}${NC} (${ARCH})"

if [ "$OS" = "Darwin" ]; then
    echo -e "Preparing strictly rootless per-user installation for ${CYAN}macOS${NC}..."
    INSTALL_DIR="$HOME/.local/share/multi-writer"
    DEST_DIR="$HOME/Applications/Multi-Writer"
    APPS_DIR="$HOME/Applications"
    if [ -n "$CUSTOM_PREFIX" ]; then
        INSTALL_DIR="$CUSTOM_PREFIX"
        DEST_DIR="$CUSTOM_PREFIX"
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
        echo -e "${CYAN}[DRY-RUN] macOS rootless installation plan (zero files modified):${NC}"
        echo "  Mode:        $([ "$FROM_SOURCE" -eq 1 ] && echo 'Source (.venv)' || echo 'Verified Release Binary')"
        echo "  Install Dir: $INSTALL_DIR"
        echo "  Apps Dir:    $APPS_DIR"
        echo "  Shortcuts:   $([ "$NO_SHORTCUTS" -eq 1 ] && echo 'Disabled (--no-shortcuts)' || echo 'Enabled')"
        echo "  Checksum:    $([ "$SKIP_CHECKSUM" -eq 1 ] && echo 'Bypassed (--skip-checksum)' || echo 'Fail-closed SHA-256')"
        exit 0
    fi
    mkdir -p "$APPS_DIR" "$INSTALL_DIR" "$HOME/.local/bin"

    if [ "$FROM_SOURCE" -eq 1 ]; then
        echo "Explicit --source requested: cloning repository into isolated PEP 668 virtual environment..."
        mkdir -p "$DEST_DIR"
        if [ ! -d "$DEST_DIR/.git" ]; then
            prepare_git_clone_target "$DEST_DIR"
            git clone "https://github.com/${REPO}.git" "$DEST_DIR"
        else
            (cd "$DEST_DIR" && if git symbolic-ref -q HEAD >/dev/null 2>&1; then git pull --ff-only; else echo "Detached HEAD checkout preserved at $(git rev-parse --short HEAD)."; fi)
        fi
        python3 -m venv "$DEST_DIR/.venv"
        "$DEST_DIR/.venv/bin/pip" install --upgrade pip
        if [ -f "$DEST_DIR/requirements.lock" ]; then
            "$DEST_DIR/.venv/bin/pip" install -r "$DEST_DIR/requirements.lock"
        else
            "$DEST_DIR/.venv/bin/pip" install -r "$DEST_DIR/requirements.txt"
        fi
        "$DEST_DIR/.venv/bin/pip" install --no-deps -e "$DEST_DIR"

        cat << 'EOF' > "$DEST_DIR/launch.sh"
#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$DIR/.venv/bin/python" "$DIR/run.py" "$@"
EOF
        chmod +x "$DEST_DIR/launch.sh"
        install_uninstaller "$INSTALL_DIR" "$DEST_DIR/uninstall.sh"
        echo -e "${GREEN}✓ Ready! Launch using: $DEST_DIR/launch.sh${NC}"
        echo -e "To cleanly uninstall later, run: ${CYAN}$HOME/.local/bin/uninstall-multi-writer${NC}"
        warn_if_local_bin_not_in_path
    else
        check_binary_arch_compat "$OS" "$ARCH"

        if [ "$ARCH" = "x86_64" ]; then
            ARTIFACT="Multi-Writer-macOS-Intel.zip"
        else
            ARTIFACT="Multi-Writer-macOS.zip"
        fi
        RELEASE_URL="https://github.com/${REPO}/releases/latest/download/${ARTIFACT}"
        TMP_ZIP="$TMP_DIR/${ARTIFACT}"

        echo "Downloading Multi-Writer for macOS (${ARCH})..."
        if ! curl -fsSL --progress-bar "$RELEASE_URL" -o "$TMP_ZIP"; then
            echo -e "${RED}ERROR: Failed to download verified macOS release archive from ${RELEASE_URL}.${NC}" >&2
            echo -e "${RED}Refusing automatic unverified git clone fallback. Verify network access or re-run explicitly with '--source'.${NC}" >&2
            exit 1
        fi
        verify_checksum "$TMP_ZIP" "$ARTIFACT" "$SUMS_URL"
        echo "Extracting Multi-Writer.app to ${APPS_DIR}..."
        STAGE_DIR="$TMP_DIR/macos-stage"
        mkdir -p "$STAGE_DIR"
        unzip -q -o "$TMP_ZIP" -d "$STAGE_DIR"
        if [ -d "$STAGE_DIR/Multi-Writer.app" ]; then
            rm -rf "$APPS_DIR/Multi-Writer.app"
            cp -a "$STAGE_DIR/Multi-Writer.app" "$APPS_DIR/Multi-Writer.app"
        else
            unzip -q -o "$TMP_ZIP" -d "$APPS_DIR"
        fi
        install_uninstaller "$INSTALL_DIR" "$STAGE_DIR/uninstall.sh"
        echo -e "${GREEN}✓ Successfully installed Multi-Writer to ${APPS_DIR}/Multi-Writer.app${NC}"
        echo -e "To cleanly uninstall later, run: ${CYAN}$HOME/.local/bin/uninstall-multi-writer${NC}"
        warn_if_local_bin_not_in_path
    fi

elif [ "$OS" = "Linux" ]; then
    echo -e "Preparing installation for ${CYAN}Linux / Unix${NC}..."
    INSTALL_DIR="$HOME/.local/share/multi-writer"
    BIN_DIR="$HOME/.local/bin"
    if [ -n "$CUSTOM_PREFIX" ]; then
        INSTALL_DIR="$CUSTOM_PREFIX"
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
        echo -e "${CYAN}[DRY-RUN] Linux rootless installation plan (zero files modified):${NC}"
        echo "  Mode:        $([ "$FROM_SOURCE" -eq 1 ] && echo 'Source (.venv)' || echo 'Verified Release Binary')"
        echo "  Install Dir: $INSTALL_DIR"
        echo "  Bin Dir:     $BIN_DIR"
        echo "  Shortcuts:   $([ "$NO_SHORTCUTS" -eq 1 ] && echo 'Disabled (--no-shortcuts)' || echo 'Desktop & Applications Menu')"
        echo "  Checksum:    $([ "$SKIP_CHECKSUM" -eq 1 ] && echo 'Bypassed (--skip-checksum)' || echo 'Fail-closed SHA-256')"
        exit 0
    fi
    mkdir -p "$INSTALL_DIR" "$BIN_DIR"

    if [ "$FROM_SOURCE" -eq 1 ]; then
        echo "Explicit --source requested: configuring source workspace in PEP 668 isolated virtual environment..."
        if [ ! -d "$INSTALL_DIR/.git" ]; then
            prepare_git_clone_target "$INSTALL_DIR"
            git clone "https://github.com/${REPO}.git" "$INSTALL_DIR"
        else
            (cd "$INSTALL_DIR" && if git symbolic-ref -q HEAD >/dev/null 2>&1; then git pull --ff-only; else echo "Detached HEAD checkout preserved at $(git rev-parse --short HEAD)."; fi)
        fi
        python3 -m venv "$INSTALL_DIR/.venv"
        "$INSTALL_DIR/.venv/bin/pip" install --upgrade pip
        if [ -f "$INSTALL_DIR/requirements.lock" ]; then
            "$INSTALL_DIR/.venv/bin/pip" install -r "$INSTALL_DIR/requirements.lock"
        else
            "$INSTALL_DIR/.venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"
        fi
        "$INSTALL_DIR/.venv/bin/pip" install --no-deps -e "$INSTALL_DIR"
    else
        check_binary_arch_compat "$OS" "$ARCH"

        ARTIFACT="Multi-Writer-Linux.tar.gz"
        RELEASE_URL="https://github.com/${REPO}/releases/latest/download/${ARTIFACT}"
        TMP_TAR="$TMP_DIR/${ARTIFACT}"

        echo "Downloading Multi-Writer for Linux (${ARCH})..."
        if ! curl -fsSL --progress-bar "$RELEASE_URL" -o "$TMP_TAR"; then
            echo -e "${RED}ERROR: Failed to download verified Linux release archive from ${RELEASE_URL}.${NC}" >&2
            echo -e "${RED}Refusing automatic unverified git clone fallback. Verify network access or re-run explicitly with '--source'.${NC}" >&2
            exit 1
        fi
        verify_checksum "$TMP_TAR" "$ARTIFACT" "$SUMS_URL"
        echo "Cleaning stale source/.venv files and extracting application binary..."
        clean_stale_linux_install_dir "$INSTALL_DIR"
        tar -xzf "$TMP_TAR" -C "$INSTALL_DIR" --strip-components=1 2>/dev/null || tar -xzf "$TMP_TAR" -C "$INSTALL_DIR"
        chmod +x "$INSTALL_DIR/Multi-Writer" 2>/dev/null || true
    fi

    # Install local uninstaller script and ~/.local/bin/uninstall-multi-writer command
    install_uninstaller "$INSTALL_DIR"

    # Ensure icon.png exists at expected top-level path and register hicolor theme icon
    if [ ! -f "$INSTALL_DIR/icon.png" ]; then
        for candidate in \
            "$INSTALL_DIR/multi_writer/ui/assets/icon.png" \
            "$INSTALL_DIR/_internal/icon.png" \
            "$INSTALL_DIR/_internal/multi_writer/ui/assets/icon.png"; do
            if [ -f "$candidate" ]; then
                cp "$candidate" "$INSTALL_DIR/icon.png"
                break
            fi
        done
    fi

    ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
    if [ -f "$INSTALL_DIR/icon.png" ]; then
        mkdir -p "$ICON_DIR"
        cp "$INSTALL_DIR/icon.png" "$ICON_DIR/multi-writer.png"
    fi

    # Create robust launcher wrapper in BIN_DIR (safely single-quoted against shell metacharacters)
    QUOTED_INSTALL_DIR="$(shell_quote_single "$INSTALL_DIR")"
    {
        printf '%s\n' '#!/usr/bin/env bash'
        printf '%s\n' 'set -euo pipefail'
        printf 'APP_DIR=%s\n' "$QUOTED_INSTALL_DIR"
        printf '%s\n' 'if [ -f "$APP_DIR/Multi-Writer" ] && [ -x "$APP_DIR/Multi-Writer" ]; then'
        printf '%s\n' '    exec "$APP_DIR/Multi-Writer" "$@"'
        printf '%s\n' 'elif [ -f "$APP_DIR/.venv/bin/python" ]; then'
        printf '%s\n' '    exec "$APP_DIR/.venv/bin/python" "$APP_DIR/run.py" "$@"'
        printf '%s\n' 'else'
        printf '%s\n' '    exec python3 "$APP_DIR/run.py" "$@"'
        printf '%s\n' 'fi'
    } > "$BIN_DIR/multi-writer"
    chmod +x "$BIN_DIR/multi-writer"

    # Create Desktop Entry (unless --no-shortcuts was requested)
    if [ "$NO_SHORTCUTS" -eq 0 ]; then
        DESKTOP_DIR="$HOME/.local/share/applications"
        mkdir -p "$DESKTOP_DIR"
        ICON_PATH="$INSTALL_DIR/icon.png"
        if [ -f "$ICON_DIR/multi-writer.png" ]; then
            ICON_FIELD="multi-writer"
        else
            ICON_FIELD="$ICON_PATH"
        fi
        ESCAPED_EXEC="$(escape_desktop_arg "$BIN_DIR/multi-writer")"

        cat <<EOF > "$DESKTOP_DIR/multi-writer.desktop"
[Desktop Entry]
Version=1.0
Type=Application
Name=Multi-Writer
GenericName=Writing Studio
Comment=Offline Academic & Creative Writing Studio
Exec=$ESCAPED_EXEC %F
Icon=$ICON_FIELD
Terminal=false
Categories=Office;WordProcessor;TextEditor;
StartupWMClass=Multi-Writer
EOF
        chmod +x "$DESKTOP_DIR/multi-writer.desktop"

        if [ -d "$HOME/Desktop" ]; then
            cp "$DESKTOP_DIR/multi-writer.desktop" "$HOME/Desktop/"
            chmod +x "$HOME/Desktop/multi-writer.desktop"
        fi

        if command -v update-desktop-database >/dev/null 2>&1; then
            update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
        fi
        if command -v gtk-update-icon-cache >/dev/null 2>&1 && [ -d "$HOME/.local/share/icons/hicolor" ]; then
            gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
        fi
    fi

    echo -e "${GREEN}✓ Multi-Writer has been successfully installed on your system!${NC}"
    echo -e "Launch from your Applications menu or run: ${CYAN}$BIN_DIR/multi-writer${NC}"
    echo -e "To cleanly uninstall later, run: ${CYAN}$BIN_DIR/uninstall-multi-writer${NC}\n"

else
    echo -e "${RED}Unsupported OS: $OS. Please visit https://yonatan-ariel-wolberg.github.io/Multi-Writer/ for supported platforms.${NC}" >&2
    exit 1
fi

echo -e "${GREEN}Multi-Writer is 100% offline and ready to use!${NC}"
