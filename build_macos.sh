#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer — HealthBeacon: macOS .app Bundle Build Script (--onedir)
# ==============================================================================
# Script:       build_macos.sh
# Layer / Role: Packaging & Distribution — HealthBeacon macOS Builder
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: bash, python3 (>= 3.9), pip, pyinstaller, requirements.lock
#
# Purpose:
#   Packages the standalone macOS `Multi-Writer.app` bundle for the host
#   architecture (arm64 or x86_64) with native `.icns` icon, offline UI assets,
#   `LICENSE`, `THIRD_PARTY_NOTICES.md`, `SECURITY.md`, `licenses/`, and the
#   dual-engine TeXAtelier <-> CodexPage compiler.
#
# Security & Rootless Invariants:
#   - Strictly rootless build & installation targeting `~/Applications`.
#   - LGPLv3 compliance: PyInstaller `--onedir --windowed` keeps LGPLv3 PySide6
#     frameworks dynamically linked under `Contents/Frameworks` and explicitly
#     excludes strong-copyleft Qt bindings.
#   - Verifies mandatory legal artifacts exist prior to packaging.
#
# Key Exports / Entrypoints:
#   - Output bundle: `dist/Multi-Writer.app`
# ==============================================================================
set -euo pipefail

# Pin macOS deployment floor to 12.0 (Monterey) so both Intel (x86_64) and Apple Silicon (arm64)
# .app bundles run cleanly on macOS 12, 13, 14, 15, and 16/26+ (paired with Qt 6.8 LTS PySide6 6.8.3).
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-12.0}"

echo "=== Building Multi-Writer for macOS ($(uname -m), MACOSX_DEPLOYMENT_TARGET=${MACOSX_DEPLOYMENT_TARGET}, LGPLv3 PySide6) ==="

# Install reproducible locked runtime dependencies and PyInstaller in active user Python env
if [ -f "requirements.lock" ]; then
    python3 -m pip install -r requirements.lock
else
    python3 -m pip install -r requirements.txt
fi
python3 -m pip install pyinstaller

# Ensure native macOS icon.icns is generated before invoking PyInstaller
if [ ! -f "icon.icns" ]; then
    python3 scripts/generate_icons.py
fi

# Verify mandatory legal and license artifacts exist before packaging
for legal_item in "LICENSE" "THIRD_PARTY_NOTICES.md" "SECURITY.md" "licenses"; do
    if [ ! -e "$legal_item" ]; then
        echo "ERROR: Required legal artifact missing: $legal_item" >&2
        exit 1
    fi
done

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
    --osx-bundle-identifier "com.yonatanwolberg.multiwriter" \
    "${EXCLUDES[@]}" \
    run.py

# Declare LSMinimumSystemVersion=12.0 explicitly in Info.plist for macOS 12+ LaunchServices compatibility
python3 - <<'PYEOF'
import pathlib, plistlib

plist_path = pathlib.Path("dist/Multi-Writer.app/Contents/Info.plist")
if plist_path.is_file():
    with plist_path.open("rb") as fh:
        data = plistlib.load(fh)
    data["LSMinimumSystemVersion"] = "12.0"
    data["NSHighResolutionCapable"] = True
    with plist_path.open("wb") as fh:
        plistlib.dump(data, fh)
    print(f"Updated {plist_path}: LSMinimumSystemVersion=12.0, NSHighResolutionCapable=True")
PYEOF

echo "=== Multi-Writer.app successfully generated in dist/Multi-Writer.app ==="
