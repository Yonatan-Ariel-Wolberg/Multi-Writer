#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: Rootless Linux XDG Desktop Integration Script
# ==============================================================================
# Script:       install_linux_desktop.sh
# Layer / Role: Packaging & Setup — HealthBeacon Linux Desktop Integrator
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, cp, mkdir, rm; optional update-desktop-database,
#               gtk-update-icon-cache
#
# Purpose:
#   Installs or cleanly removes the per-user XDG `.desktop` launcher, hicolor
#   application icon, and MIME file associations for Multi-Writer:
#     ./install_linux_desktop.sh             # Install launcher & icon
#     ./install_linux_desktop.sh --uninstall # Remove launcher & icon
#
# Security & Rootless Invariants:
#   - 100% rootless: writes strictly inside `$HOME/.local/share/applications`,
#     `$HOME/.local/share/icons/hicolor`, and `$HOME/Desktop`.
#   - Never modifies `/usr/share` or requires elevated system privileges.
#
# Key Exports / Entrypoints:
#   - CLI flags: default (install), `--uninstall`
#   - Shell helpers: `refresh_desktop_caches`
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$SCRIPT_DIR"
ICON_PATH="$APP_DIR/icon.png"
APPLICATIONS_DIR="$HOME/.local/share/applications"
LAUNCHER_PATH="$APPLICATIONS_DIR/multi-writer.desktop"
DESKTOP_SHORTCUT="$HOME/Desktop/multi-writer.desktop"
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
INSTALLED_ICON="$ICON_DIR/multi-writer.png"

refresh_desktop_caches() {
    if [ -d "$APPLICATIONS_DIR" ] && command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$APPLICATIONS_DIR" 2>/dev/null || true
    fi
    if [ -d "$HOME/.local/share/icons/hicolor" ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
    fi
}

if [ "${1:-}" = "--uninstall" ]; then
    echo "Removing Multi-Writer Linux Desktop launcher and icon..."
    rm -f "$LAUNCHER_PATH" "$DESKTOP_SHORTCUT"
    shopt -s nullglob
    for icon_file in "$HOME"/.local/share/icons/hicolor/*/apps/multi-writer.png; do
        rm -f "$icon_file"
    done
    shopt -u nullglob
    refresh_desktop_caches
    echo "✅ Multi-Writer desktop entry and icons have been cleanly removed."
    exit 0
fi

mkdir -p "$APPLICATIONS_DIR"

# Prefer bundled standalone binary, then isolated .venv Python, then system python3
if [ -x "$APP_DIR/bin/Multi-Writer" ]; then
    EXEC_LINE="\"$APP_DIR/bin/Multi-Writer\" %F"
elif [ -x "$APP_DIR/Multi-Writer" ]; then
    EXEC_LINE="\"$APP_DIR/Multi-Writer\" %F"
elif [ -x "$APP_DIR/dist/Multi-Writer/Multi-Writer" ]; then
    EXEC_LINE="\"$APP_DIR/dist/Multi-Writer/Multi-Writer\" %F"
elif [ -x "$APP_DIR/.venv/bin/python3" ]; then
    EXEC_LINE="\"$APP_DIR/.venv/bin/python3\" \"$APP_DIR/run.py\" %F"
elif [ -x "$APP_DIR/.venv/bin/python" ]; then
    EXEC_LINE="\"$APP_DIR/.venv/bin/python\" \"$APP_DIR/run.py\" %F"
else
    EXEC_LINE="python3 \"$APP_DIR/run.py\" %F"
fi

ICON_VALUE="$ICON_PATH"
if [ -f "$ICON_PATH" ]; then
    mkdir -p "$ICON_DIR"
    cp "$ICON_PATH" "$INSTALLED_ICON"
    ICON_VALUE="multi-writer"
fi

echo "Creating Linux Desktop launcher at $LAUNCHER_PATH..."

cat > "$LAUNCHER_PATH" << EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Multi-Writer
GenericName=Offline Writing Studio
Comment=Offline Academic & Creative Writing Studio (Overleaf, Scrivener, Markdown, DOCX, Zotero, Mendeley, Plottr)
Exec=$EXEC_LINE
Icon=$ICON_VALUE
Terminal=false
Categories=Office;WordProcessor;TextEditor;Publishing;Science;Education;
MimeType=application/x-multi-writer;text/markdown;text/x-markdown;
StartupNotify=true
StartupWMClass=Multi-Writer
EOF

chmod +x "$LAUNCHER_PATH"
refresh_desktop_caches

echo "✅ Multi-Writer has been registered in your application menu with icon!"
echo "You can now launch Multi-Writer from your desktop application launcher."
echo "To remove the launcher later, run: $SCRIPT_DIR/install_linux_desktop.sh --uninstall"
