#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — Linux / Unix Standalone Binary Build Script (--onedir)
# ==============================================================================
# Script:       build_unix.sh
# Layer:        Packaging & Scripts
# License:      MIT (Commercial-Safe, Clean-Room Open Source)
# Purpose:      Packages the Linux/Unix standalone Multi-Writer executable in a
#               PyInstaller --onedir directory layout with bundled offline UI
#               assets, application icons, THIRD_PARTY_NOTICES.md, and the
#               dual-engine LaTeX <-> DOCX compiler.
# Invariants:
#   - Strictly rootless build & output: never requires sudo or system paths.
#   - LGPLv3 compliance: PyInstaller defaults to --onedir so PySide6 shared
#     libraries remain dynamically linked and user-replaceable alongside the
#     app, while PyQt6 is explicitly excluded and THIRD_PARTY_NOTICES.md ships.
#   - Uses targeted PySide6 hidden imports instead of whole-package collection
#     to keep binary size lean while retaining WebEngine/Quick/QML dependencies.
# ==============================================================================
set -euo pipefail

echo "=== Multi-Writer Unix Build Script ($(uname -m), LGPLv3 PySide6) ==="
# Install runtime + PyInstaller dependencies into the active user environment
python3 -m pip install -r requirements.txt
python3 -m pip install pyinstaller

# Regenerate multi-resolution icon assets if absent from a fresh checkout
if [ ! -f "icon.png" ]; then
    python3 scripts/generate_icons.py
fi

# Prune unused Qt hardware/test modules and strictly exclude GPLv3 PyQt6
EXCLUDES=(
    --exclude-module PySide6.QtBluetooth
    --exclude-module PySide6.QtSensors
    --exclude-module PySide6.QtNfc
    --exclude-module PySide6.QtTest
    --exclude-module PyQt6
)

# Clear stale PyInstaller artifacts so LGPLv3 library lists stay reproducible
rm -rf build dist

echo "Packaging standalone --onedir binary with PyInstaller (LGPLv3 PySide6)..."
# PyInstaller uses --onedir by default (required for LGPLv3 dynamic linking of PySide6)
pyinstaller \
    --clean \
    --noconfirm \
    --noconsole \
    --windowed \
    --name "Multi-Writer" \
    --icon "icon.png" \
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
    "${EXCLUDES[@]}" \
    run.py

echo "=== Build Complete! Executable is located in dist/Multi-Writer/Multi-Writer ==="
