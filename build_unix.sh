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

echo "Packaging standalone binary with PyInstaller..."
pyinstaller \
    --noconsole \
    --windowed \
    --name "Multi-Writer" \
    --icon "icon.png" \
    --add-data "multi_writer/ui/assets:multi_writer/ui/assets" \
    --add-data "icon.png:." \
    --collect-all PyQt6 \
    --collect-all PyQt6.QtWebEngineCore \
    --collect-all PyQt6.QtWebEngineWidgets \
    --collect-all PyQt6.QtWebChannel \
    --hidden-import multi_writer \
    --hidden-import multiwriter \
    --hidden-import lxml \
    --hidden-import pypdf \
    --hidden-import cryptography \
    "${EXCLUDES[@]}" \
    run.py

echo "=== Build Complete! Executable is located in dist/Multi-Writer/Multi-Writer ==="
