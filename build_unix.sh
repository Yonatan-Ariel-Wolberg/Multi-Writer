#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer Linux / Unix Standalone Binary Build Script
# Packages standalone executable with bundled icons and dual-engine modules.
# NOTE: PyQt6/PyQt6-WebEngine desktop bundles carry GPLv3 obligations.
# ==============================================================================
set -euo pipefail

echo "=== Multi-Writer Unix Build Script ($(uname -m)) ==="
python3 -m pip install -r requirements.txt
python3 -m pip install pyinstaller

if [ ! -f "icon.png" ]; then
    python3 scripts/generate_icons.py
fi

EXCLUDES=(
    --exclude-module PyQt6.QtBluetooth
    --exclude-module PyQt6.QtSensors
    --exclude-module PyQt6.QtNfc
    --exclude-module PyQt6.QtTest
)

rm -rf build dist

echo "Packaging standalone binary with PyInstaller..."
pyinstaller \
    --clean \
    --noconfirm \
    --noconsole \
    --windowed \
    --name "Multi-Writer" \
    --icon "icon.png" \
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
    "${EXCLUDES[@]}" \
    run.py

echo "=== Build Complete! Executable is located in dist/Multi-Writer/Multi-Writer ==="
