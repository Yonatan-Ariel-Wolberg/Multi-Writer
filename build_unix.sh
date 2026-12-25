#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: Linux / Unix Standalone Binary Build Script (--onedir)
# ==============================================================================
# Script:       build_unix.sh
# Layer / Role: Packaging & Distribution — HealthBeacon Unix Builder
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, python3 (>= 3.9), pip, pyinstaller, requirements.lock
#
# Purpose:
#   Packages the Linux/Unix standalone Multi-Writer executable in a PyInstaller
#   `--onedir` layout bundling offline UI assets, multi-resolution icons,
#   `LICENSE`, `THIRD_PARTY_NOTICES.md`, `SECURITY.md`, `licenses/`, dynamic
#   markdown/pybtex/plotly data, and the dual-engine TeXAtelier <-> Folio
#   Canvas compiler (`multiwriter`).
#
# Security & Rootless Invariants:
#   - Strictly rootless user-space build & output; never requires elevated
#     system privileges or writes to system directories.
#   - LGPLv3 compliance: PyInstaller `--onedir` keeps LGPLv3 `PySide6` shared
#     libraries dynamically linked and user-replaceable alongside the binary,
#     explicitly excludes strong-copyleft Qt bindings, and ships full licenses.
#   - Verifies mandatory legal artifacts exist before invoking PyInstaller.
#
# Key Exports / Entrypoints:
#   - Output bundle: `dist/Multi-Writer/` (`--onedir` executable + LGPLv3 libs)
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
