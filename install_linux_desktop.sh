#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer Linux Desktop Integration Script
# Creates system launcher, registers application icon, and binds file associations.
# ==============================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$SCRIPT_DIR"
ICON_PATH="$APP_DIR/icon.png"
LAUNCHER_PATH="$HOME/.local/share/applications/multi-writer.desktop"

mkdir -p "$HOME/.local/share/applications"

echo "Creating Linux Desktop launcher at $LAUNCHER_PATH..."

cat > "$LAUNCHER_PATH" << EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Multi-Writer
GenericName=Offline Writing Studio
Comment=Offline Academic & Creative Writing Studio (Overleaf, Scrivener, Markdown, DOCX, Zotero, Mendeley, Plottr)
Exec=python3 "$APP_DIR/run.py" %F
Icon=$ICON_PATH
Terminal=false
Categories=Office;WordProcessor;TextEditor;Publishing;Science;Education;
MimeType=application/x-multi-writer;text/markdown;text/x-markdown;
StartupNotify=true
StartupWMClass=Multi-Writer
EOF

chmod +x "$LAUNCHER_PATH"

# Update desktop database if command exists
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
fi

echo "✅ Multi-Writer has been registered in your application menu with icon!"
echo "You can now launch Multi-Writer from your desktop application launcher."
