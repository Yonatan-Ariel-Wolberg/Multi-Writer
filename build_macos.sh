#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — macOS .app Bundle Build Script (Host Architecture, --onedir)
# ==============================================================================
# Script:       build_macos.sh
# Layer:        Packaging & Scripts
# License:      MIT (Commercial-Safe, Clean-Room Open Source)
# Purpose:      Packages the standalone macOS Multi-Writer.app bundle for the
#               host architecture (Apple Silicon or Intel) with native .icns
#               icon, offline UI assets, THIRD_PARTY_NOTICES.md, and dual-engine
#               LaTeX <-> DOCX compiler modules.
# Invariants:
#   - Strictly rootless build & installation (bundles install under ~/Applications).
#   - LGPLv3 compliance: PyInstaller --onedir (--windowed) keeps PySide6 Qt
#     frameworks dynamically linked inside Contents/Frameworks, excludes PyQt6,
#     and avoids fragile manual symlink rewriting inside macOS .framework trees.
#   - Preserves QtWebEngine runtime dependencies without whole-package collection.
# ==============================================================================
set -euo pipefail

echo "=== Building Multi-Writer for macOS ($(uname -m), LGPLv3 PySide6) ==="

# Install runtime dependencies and PyInstaller in the active user Python environment
python3 -m pip install -r requirements.txt
python3 -m pip install pyinstaller

# Ensure native macOS icon.icns is generated before invoking PyInstaller
if [ ! -f "icon.icns" ]; then
    python3 scripts/generate_icons.py
fi

# Fall back gracefully to PNG if Pillow ICNS writing is unavailable on the host
ICON_FILE="icon.icns"
if [ ! -f "$ICON_FILE" ]; then
    ICON_FILE="icon.png"
fi

# Strip unused Qt hardware/test modules and strictly exclude GPLv3 PyQt6
EXCLUDES=(
    --exclude-module PySide6.QtBluetooth
    --exclude-module PySide6.QtSensors
    --exclude-module PySide6.QtNfc
    --exclude-module PySide6.QtTest
    --exclude-module PyQt6
)

# Clean previous build outputs so macOS bundle signatures and frameworks stay fresh
rm -rf build dist

# Build --onedir .app bundle (letting PyInstaller preserve macOS .framework symlink layout)
pyinstaller \
    --clean \
    --noconfirm \
    --windowed \
    --noconsole \
    --name "Multi-Writer" \
    --icon "$ICON_FILE" \
    --add-data "multi_writer/ui/assets:multi_writer/ui/assets" \
    --add-data "icon.png:." \
    --add-data "THIRD_PARTY_NOTICES.md:." \
    --hidden-import PySide6.QtCore \
    --hidden-import PySide6.QtGui \
    --hidden-import PySide6.QtWidgets \
    --hidden-import PySide6.QtNetwork \
    --hidden-import PySide6.QtPrintSupport \
    --hidden-import PySide6.QtSvg \
    --hidden-import PySide6.QtSvgWidgets \
    --hidden-import PySide6.QtWebChannel \
    --hidden-import PySide6.QtWebEngineCore \
    --hidden-import PySide6.QtWebEngineWidgets \
    --hidden-import multi_writer \
    --hidden-import multiwriter \
    --hidden-import lxml \
    --hidden-import pypdf \
    --hidden-import cryptography \
    --osx-bundle-identifier "com.yonatanwolberg.multiwriter" \
    "${EXCLUDES[@]}" \
    run.py

echo "=== Multi-Writer.app successfully generated in dist/Multi-Writer.app ==="
