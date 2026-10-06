#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer macOS App Bundle Build Script
# Packages standalone Multi-Writer.app with Retina support and bundled icon.
# ==============================================================================
set -e

echo "=== Building Multi-Writer for macOS ==="

python3 -m pip install -r requirements.txt
python3 -m pip install pyinstaller

# Exclude unused bulky Qt modules to keep app lightweight
EXCLUDES="--exclude-module PyQt6.QtQuick --exclude-module PyQt6.QtQml --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtTest"

pyinstaller \
    --windowed \
    --noconsole \
    --name "Multi-Writer" \
    --icon "icon.png" \
    --add-data "multi_writer/ui/assets:multi_writer/ui/assets" \
    --collect-all PyQt6 \
    --hidden-import multi_writer \
    --osx-bundle-identifier "com.yonatanwolberg.multiwriter" \
    $EXCLUDES \
    run.py

echo "=== Multi-Writer.app successfully generated in dist/Multi-Writer.app ==="
