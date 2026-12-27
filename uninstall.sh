#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: Rootless Graceful macOS & Linux Uninstaller
# ==============================================================================
# Script:       uninstall.sh (byte-identical mirror: docs/uninstall.sh)
# Layer / Role: Packaging & Setup — HealthBeacon Clean Uninstaller
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, rm, mkdir, grep (POSIX core utilities)
#
# Purpose:
#   Gracefully removes Multi-Writer application binaries, wrappers, desktop
#   shortcuts, offline AI bundles, and TeX cache packs from per-user space on
#   macOS and Linux while preserving user manuscripts by default:
#     curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.sh | bash
#
# Security & Rootless Invariants:
#   - 100% rootless per-user cleanup; never requires elevated privileges.
#   - `validate_safe_prefix` refuses `/`, `$HOME`, empty, or newline-tainted
#     `--prefix` arguments before any removal runs.
#   - User manuscripts in `~/Documents/Multi-Writer Projects` remain untouched
#     unless `--purge-user-data` is explicitly passed; `--dry-run` mutates nothing.
#
# Key Exports / Entrypoints:
#   - CLI flags: `--dry-run`, `--keep-config`, `--prefix <dir>`,
#                `--purge-user-data`, `-y|--yes`, `-h|--help`
#   - Shell helpers: `validate_safe_prefix`
# ==============================================================================
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[0;33m'
NC='\033[0m'

PURGE_USER_DATA=0
ASSUME_YES=0
DRY_RUN=0
KEEP_CONFIG=0
CUSTOM_PREFIX=""
REMOVED_COUNT=0

validate_safe_prefix() {
    local val="$1"
    if [ -z "$val" ] || [[ "$val" == *$'\n'* ]] || [[ "$val" == *$'\r'* ]]; then
        echo -e "${RED}ERROR: Invalid --prefix path.${NC}" >&2
        exit 2
    fi
    if [ "$val" = "/" ] || [ "$val" = "$HOME" ] || [ "$val" = "${HOME}/" ]; then
        echo -e "${RED}ERROR: Refusing protected --prefix path: ${val}${NC}" >&2
        exit 2
    fi
}

while [ "$#" -gt 0 ]; do
    arg="$1"
    case "$arg" in
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --keep-config)
            KEEP_CONFIG=1
            shift
            ;;
        --prefix)
            shift
            if [ "$#" -lt 1 ]; then
                echo -e "${RED}ERROR: --prefix requires a directory argument.${NC}" >&2
                exit 2
            fi
            validate_safe_prefix "$1"
            CUSTOM_PREFIX="$1"
            shift
            ;;
        --prefix=*)
            CUSTOM_PREFIX="${arg#*=}"
            validate_safe_prefix "$CUSTOM_PREFIX"
            shift
            ;;
        --purge-user-data)
            PURGE_USER_DATA=1
            shift
            ;;
        -y|--yes)
            ASSUME_YES=1
            shift
            ;;
        -h|--help)
            echo "Multi-Writer Clean Uninstaller (macOS & Linux)"
            echo "Usage: uninstall.sh [--dry-run] [--keep-config] [--prefix <dir>] [--purge-user-data] [-y|--yes]"
            echo "  --dry-run           Preview exact items to remove without deleting anything"
            echo "  --keep-config       Keep user preferences in ~/.config / Library/Preferences"
            echo "  --prefix <dir>      Remove a custom per-user installation directory"
            echo "  --purge-user-data   Also remove user manuscripts in ~/Documents/Multi-Writer Projects"
            echo "  -y, --yes           Do not prompt for confirmation"
            exit 0
            ;;
        *)
            echo -e "${RED}Unknown option: ${arg}${NC}" >&2
            exit 1
            ;;
    esac
done

remove_path_safely() {
    local target="$1"
    if [ -z "$target" ] || [ "$target" = "/" ] || [ "$target" = "$HOME" ] || [ "$target" = "${HOME}/" ]; then
        echo -e "  ${RED}! Refused protected path:${NC} $target" >&2
        return 0
    fi
    if [ -e "$target" ] || [ -L "$target" ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            echo -e "  ${CYAN}[DRY-RUN would remove]:${NC} $target"
            REMOVED_COUNT=$((REMOVED_COUNT + 1))
            return 0
        fi
        if rm -rf -- "$target" 2>/dev/null; then
            echo -e "  ${GREEN}✓ Removed:${NC} $target"
            REMOVED_COUNT=$((REMOVED_COUNT + 1))
        else
            echo -e "  ${YELLOW}! Could not remove (check permissions):${NC} $target"
        fi
    fi
}

stop_running_multi_writer() {
    echo -e "${YELLOW}Stopping any running Multi-Writer processes...${NC}"
    if command -v pkill >/dev/null 2>&1; then
        pkill -x "Multi-Writer" 2>/dev/null || true
    fi

    # Safely stop Python run.py instances without ever matching this script or its parent shell
    if command -v ps >/dev/null 2>&1; then
        local self_pid="$$"
        local parent_pid="${PPID:-0}"
        local pid args
        while read -r pid args; do
            [ -z "$pid" ] && continue
            [ "$pid" = "$self_pid" ] && continue
            [ "$pid" = "$parent_pid" ] && continue
            case "$args" in
                *uninstall*) continue ;;
                *[Mm]ulti-[Ww]riter/run.py*|*[Mm]ulti_[Ww]riter/run.py*|*ollama_bundle*ollama*)
                    kill "$pid" 2>/dev/null || true
                    ;;
            esac
        done < <(ps -eo pid=,args= 2>/dev/null || true)
    fi
}

echo -e "${CYAN}=== Multi-Writer Clean Uninstaller ===${NC}"
OS="$(uname -s)"
echo -e "Detected OS: ${GREEN}${OS}${NC}"
if [ "$DRY_RUN" -eq 1 ]; then
    echo -e "${CYAN}Mode: DRY-RUN preview (zero files will be modified or deleted)${NC}"
else
    stop_running_multi_writer
fi

if [ -n "$CUSTOM_PREFIX" ]; then
    remove_path_safely "$CUSTOM_PREFIX"
fi

if [ "$OS" = "Darwin" ]; then
    echo -e "${YELLOW}Removing macOS application bundle, launchers, and caches...${NC}"
    if [ -e "/Applications/Multi-Writer.app" ]; then
        if [ -w "/Applications/Multi-Writer.app" ] && [ -w "/Applications" ]; then
            remove_path_safely "/Applications/Multi-Writer.app"
        else
            echo -e "  ${YELLOW}Notice: /Applications/Multi-Writer.app is owned by another user or root.${NC}"
            echo -e "  ${YELLOW}        Move it to Trash in Finder to remove the shared /Applications bundle.${NC}"
        fi
    fi

    remove_path_safely "$HOME/Applications/Multi-Writer.app"
    remove_path_safely "$HOME/Applications/Multi-Writer/ollama_bundle"
    remove_path_safely "$HOME/Applications/Multi-Writer"
    remove_path_safely "$HOME/Desktop/Multi-Writer.command"
    remove_path_safely "$HOME/.local/share/multi-writer/ollama_models"
    remove_path_safely "$HOME/.local/share/multi-writer/ollama_bundle"
    remove_path_safely "$HOME/.local/share/multi-writer/tex_bundle"
    remove_path_safely "$HOME/.local/share/multi-writer"
    remove_path_safely "$HOME/.local/bin/multi-writer"
    remove_path_safely "$HOME/.local/bin/uninstall-multi-writer"
    remove_path_safely "$HOME/Library/Application Support/Multi-Writer/ollama_models"
    remove_path_safely "$HOME/Library/Application Support/Multi-Writer/ollama_bundle"
    remove_path_safely "$HOME/Library/Application Support/Multi-Writer/tex_bundle"
    remove_path_safely "$HOME/Library/Caches/MultiWriterStudio"
    remove_path_safely "$HOME/Library/Caches/Multi-Writer"
    remove_path_safely "$HOME/Library/Saved Application State/com.multiwriterstudio.Multi-Writer.savedState"
    remove_path_safely "$HOME/Library/Saved Application State/com.yonatanwolberg.multiwriter.savedState"
    if [ "$KEEP_CONFIG" -eq 0 ]; then
        remove_path_safely "$HOME/Library/Application Support/MultiWriterStudio"
        remove_path_safely "$HOME/Library/Application Support/Multi-Writer"
        remove_path_safely "$HOME/Library/Preferences/com.multiwriterstudio.Multi-Writer.plist"
        remove_path_safely "$HOME/Library/Preferences/com.yonatanwolberg.multiwriter.plist"
    else
        echo -e "  ${CYAN}✓ Kept user preferences (--keep-config).${NC}"
    fi

elif [ "$OS" = "Linux" ]; then
    echo -e "${YELLOW}Removing Linux application files, offline AI models, desktop entries, icons, and caches...${NC}"
    remove_path_safely "$HOME/.local/share/multi-writer/ollama_models"
    remove_path_safely "$HOME/.local/share/multi-writer/ollama_bundle"
    remove_path_safely "$HOME/.local/share/multi-writer/tex_bundle"
    remove_path_safely "$HOME/.local/share/multi-writer"
    remove_path_safely "$HOME/.local/bin/multi-writer"
    remove_path_safely "$HOME/.local/bin/uninstall-multi-writer"
    remove_path_safely "$HOME/.local/share/applications/multi-writer.desktop"
    remove_path_safely "$HOME/Desktop/multi-writer.desktop"

    # Remove hicolor icon registrations safely without tripping on empty globs
    shopt -s nullglob
    for icon_file in "$HOME"/.local/share/icons/hicolor/*/apps/multi-writer.png; do
        remove_path_safely "$icon_file"
    done
    shopt -u nullglob

    if [ "$KEEP_CONFIG" -eq 0 ]; then
        remove_path_safely "$HOME/.config/MultiWriterStudio"
        remove_path_safely "$HOME/.config/Multi-Writer"
    else
        echo -e "  ${CYAN}✓ Kept user preferences in ~/.config (--keep-config).${NC}"
    fi
    remove_path_safely "$HOME/.cache/MultiWriterStudio"
    remove_path_safely "$HOME/.cache/Multi-Writer"
    remove_path_safely "$HOME/.local/share/MultiWriterStudio"
    remove_path_safely "$HOME/.local/share/Multi-Writer/ollama_models"
    remove_path_safely "$HOME/.local/share/Multi-Writer/ollama_bundle"
    remove_path_safely "$HOME/.local/share/Multi-Writer"

    if [ "$DRY_RUN" -eq 0 ]; then
        if [ -d "$HOME/.local/share/applications" ] && command -v update-desktop-database >/dev/null 2>&1; then
            update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
        fi
        if [ -d "$HOME/.local/share/icons/hicolor" ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
            gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
        fi
    fi
else
    echo -e "${YELLOW}Unrecognized Unix OS (${OS}); removing generic ~/.local/share/multi-writer paths...${NC}"
    remove_path_safely "$HOME/.local/share/multi-writer/ollama_models"
    remove_path_safely "$HOME/.local/share/multi-writer/ollama_bundle"
    remove_path_safely "$HOME/.local/share/multi-writer"
    remove_path_safely "$HOME/.local/bin/multi-writer"
    remove_path_safely "$HOME/.local/bin/uninstall-multi-writer"
fi

if [ "$PURGE_USER_DATA" -eq 1 ]; then
    DO_PURGE=1
    if [ "$ASSUME_YES" -ne 1 ] && [ -t 0 ]; then
        printf "Delete user manuscripts in %s/Documents/Multi-Writer Projects and %s/Multi-Writer Projects? [y/N]: " "$HOME" "$HOME"
        read -r answer || answer=""
        case "$answer" in
            y|Y|yes|YES) DO_PURGE=1 ;;
            *) DO_PURGE=0 ;;
        esac
    fi
    if [ "$DO_PURGE" -eq 1 ]; then
        echo -e "${YELLOW}Purging user manuscripts (--purge-user-data)...${NC}"
        remove_path_safely "$HOME/Documents/Multi-Writer Projects"
        remove_path_safely "$HOME/Multi-Writer Projects"
        remove_path_safely "$HOME/.multi_writer"
    else
        echo -e "${CYAN}Skipped purging user manuscripts.${NC}"
        PURGE_USER_DATA=0
    fi
fi

echo ""
if [ "$DRY_RUN" -eq 1 ]; then
    echo -e "${CYAN}✓ Dry-run complete: ${REMOVED_COUNT} item(s) would be removed (0 modified).${NC}"
else
    echo -e "${GREEN}✓ Multi-Writer has been cleanly uninstalled (${REMOVED_COUNT} item(s) removed)!${NC}"
fi
if [ "$PURGE_USER_DATA" -eq 1 ]; then
    echo -e "${YELLOW}User manuscripts were also removed (--purge-user-data).${NC}"
else
    echo -e "${CYAN}Your manuscripts in '$HOME/Documents/Multi-Writer Projects' (and '$HOME/Multi-Writer Projects') were preserved safely.${NC}"
    echo "To also delete user manuscripts, re-run with: --purge-user-data --yes"
fi
