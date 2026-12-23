#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — Linux / Unix Standalone Binary Build Script (--onedir)
# ==============================================================================
# Script:       build_unix.sh
# Layer:        Packaging & Scripts
# License:      MIT (Commercial-Safe, Clean-Room Open Source)
# Purpose:      Packages the Linux/Unix standalone Multi-Writer executable in a
#               PyInstaller --onedir directory layout with bundled offline UI
#               assets, application icons, LICENSE, THIRD_PARTY_NOTICES.md,
#               SECURITY.md, licenses/, dynamic markdown/pybtex/plotly data,
#               and the dual-engine LaTeX <-> DOCX compiler.
# Invariants:
#   - Strictly rootless build & output: never requires sudo or system paths.
#   - LGPLv3 compliance: PyInstaller defaults to --onedir so PySide6 shared
#     libraries remain dynamically linked and user-replaceable alongside the
#     app, while PyQt6 is explicitly excluded and full license texts ship.
#   - Uses targeted PySide6 hidden imports instead of whole-package collection
#     to keep binary size lean while retaining WebEngine/Quick/QML dependencies.
# ==============================================================================
set -euo pipefail

echo "=== Multi-Writer Unix Build Script ($(uname -m), LGPLv3 PySide6) ==="
# Install reproducible locked runtime + PyInstaller dependencies into active user env
if [ -f "requirements.lock" ]; then
    python3 -m pip install -r requirements.lock
else
    python3 -m pip install -r requirements.txt
fi
python3 -m pip install pyinstaller

# Regenerate multi-resolution icon assets if absent from a fresh checkout
if [ ! -f "icon.png" ]; then
    python3 scripts/generate_icons.py
fi

# Verify mandatory legal and license artifacts exist before packaging
for legal_item in "LICENSE" "THIRD_PARTY_NOTICES.md" "SECURITY.md" "licenses"; do
    if [ ! -e "$legal_item" ]; then
        echo "ERROR: Required legal artifact missing: $legal_item" >&2
        exit 1
    fi
done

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
    --add-data "LICENSE:." \
    --add-data "THIRD_PARTY_NOTICES.md:." \
    --add-data "SECURITY.md:." \
    --add-data "licenses:licenses" \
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
    --hidden-import markdown \
    --hidden-import markdown.extensions \
    --hidden-import markdown.extensions.tables \
    --hidden-import markdown.extensions.fenced_code \
    --hidden-import markdown.extensions.toc \
    --collect-submodules markdown.extensions \
    --hidden-import pybtex \
    --hidden-import pybtex.database \
    --hidden-import pybtex.database.input.bibtex \
    --hidden-import pybtex.database.output.bibtex \
    --collect-submodules pybtex.database \
    --collect-data pybtex \
    --hidden-import plotly \
    --hidden-import plotly.graph_objects \
    --collect-data plotly \
    "${EXCLUDES[@]}" \
    run.py

echo "=== Build Complete! Executable is located in dist/Multi-Writer/Multi-Writer ==="
