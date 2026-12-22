#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer macOS App Bundle Build Script (Host Architecture)
# Packages standalone Multi-Writer.app with native .icns icon.
# NOTE: PyQt6/PyQt6-WebEngine desktop bundles carry GPLv3 obligations.
# ==============================================================================
set -euo pipefail

echo "=== Building Multi-Writer for macOS ($(uname -m)) ==="

python3 -m pip install -r requirements.txt
python3 -m pip install pyinstaller

# Ensure native macOS icon.icns is up to date
if [ ! -f "icon.icns" ]; then
    python3 scripts/generate_icons.py
fi

ICON_FILE="icon.icns"
if [ ! -f "$ICON_FILE" ]; then
    ICON_FILE="icon.png"
fi

EXCLUDES=(
    --exclude-module PyQt6.QtBluetooth
    --exclude-module PyQt6.QtSensors
    --exclude-module PyQt6.QtNfc
    --exclude-module PyQt6.QtTest
)

rm -rf build dist

pyinstaller \
    --clean \
    --noconfirm \
    --windowed \
    --noconsole \
    --name "Multi-Writer" \
    --icon "$ICON_FILE" \
    --add-data "multi_writer/ui/assets:multi_writer/ui/assets" \
    --add-data "icon.png:." \
    --hidden-import PyQt6.QtCore \
    --hidden-import PyQt6.QtGui \
    --hidden-import PyQt6.QtWidgets \
    --hidden-import PyQt6.QtNetwork \
    --hidden-import PyQt6.QtPrintSupport \
    --hidden-import PyQt6.QtSvg \
    --hidden-import PyQt6.QtSvgWidgets \
    --hidden-import PyQt6.QtWebChannel \
    --hidden-import PyQt6.QtWebEngineCore \
    --hidden-import PyQt6.QtWebEngineWidgets \
    --hidden-import multi_writer \
    --hidden-import multiwriter \
    --hidden-import lxml \
    --hidden-import pypdf \
    --hidden-import cryptography \
    --osx-bundle-identifier "com.yonatanwolberg.multiwriter" \
    "${EXCLUDES[@]}" \
    run.py

echo "=== Multi-Writer.app successfully generated in dist/Multi-Writer.app ==="
