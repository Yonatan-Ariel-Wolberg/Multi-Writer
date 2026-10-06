#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer Linux / Unix Standalone Binary Build Script
# Packages standalone executable with bundled icon and size optimizations.
# ==============================================================================
set -e

echo "=== Multi-Writer Unix Build Script ==="
python3 -m pip install -r requirements.txt
python3 -m pip install pyinstaller

EXCLUDES="--exclude-module PyQt6.QtQuick --exclude-module PyQt6.QtQml --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtTest"

echo "Packaging standalone binary with PyInstaller..."
pyinstaller \
    --noconsole \
    --windowed \
    --name "Multi-Writer" \
    --icon "icon.png" \
    --add-data "multi_writer/ui/assets:multi_writer/ui/assets" \
    --collect-all PyQt6 \
    --hidden-import multi_writer \
    $EXCLUDES \
    run.py

echo "=== Build Complete! Executable is located in dist/Multi-Writer/Multi-Writer ==="
