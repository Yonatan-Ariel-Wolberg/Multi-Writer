@echo off
setlocal enabledelayedexpansion
rem ==============================================================================
rem Multi-Writer — Windows Standalone Executable Build Script (--onedir)
rem ==============================================================================
rem Script:       build_windows.bat
rem Layer:        Packaging & Scripts
rem License:      MIT (Commercial-Safe, Clean-Room Open Source)
rem Purpose:      Packages dist\Multi-Writer\Multi-Writer.exe via PyInstaller
rem               for direct ZIP distribution and Inno Setup wizard packaging.
rem Invariants:
rem   - Strictly rootless build & installation (targets per-user LocalAppData).
rem   - LGPLv3 compliance: PyInstaller defaults to --onedir so PySide6 DLLs
rem     remain dynamically linked and user-replaceable; PyQt6 is excluded and
rem     LICENSE, THIRD_PARTY_NOTICES.md, SECURITY.md, and licenses\ are bundled.
rem   - Uses explicit PySide6 hidden imports plus markdown/pybtex/plotly data.
rem ==============================================================================

echo === Multi-Writer Windows Build Script (LGPLv3 PySide6) ===
rem Install reproducible locked runtime dependencies and PyInstaller into active Python env
if exist "requirements.lock" (
    python -m pip install -r requirements.lock
) else (
    python -m pip install -r requirements.txt
)
if errorlevel 1 exit /b 1
python -m pip install pyinstaller
if errorlevel 1 exit /b 1

rem Generate multi-resolution icon.ico if missing from a fresh checkout
if not exist "icon.ico" (
    python scripts\generate_icons.py
    if errorlevel 1 exit /b 1
)

rem Verify mandatory legal and license artifacts exist before packaging
if not exist "LICENSE" exit /b 1
if not exist "THIRD_PARTY_NOTICES.md" exit /b 1
if not exist "SECURITY.md" exit /b 1
if not exist "licenses" exit /b 1

rem Clean stale build and dist trees so outputs stay reproducible
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"

rem Exclude unused Qt hardware/test modules and strictly block GPLv3 PyQt6
set EXCLUDES=--exclude-module PySide6.QtBluetooth --exclude-module PySide6.QtSensors --exclude-module PySide6.QtNfc --exclude-module PySide6.QtTest --exclude-module PyQt6

echo Packaging standalone --onedir binary with PyInstaller (LGPLv3 PySide6)...
rem Windows PyInstaller --add-data uses semicolon (;) path separators and --onedir layout
pyinstaller --clean --noconfirm --noconsole --windowed --name "Multi-Writer" --icon "icon.ico" --add-data "multi_writer\ui\assets;multi_writer\ui\assets" --add-data "icon.png;." --add-data "LICENSE;." --add-data "THIRD_PARTY_NOTICES.md;." --add-data "SECURITY.md;." --add-data "licenses;licenses" --hidden-import PySide6.QtCore --hidden-import PySide6.QtGui --hidden-import PySide6.QtWidgets --hidden-import PySide6.QtNetwork --hidden-import PySide6.QtPrintSupport --hidden-import PySide6.QtSvg --hidden-import PySide6.QtSvgWidgets --hidden-import PySide6.QtWebChannel --hidden-import PySide6.QtWebEngineCore --hidden-import PySide6.QtWebEngineWidgets --hidden-import multi_writer --hidden-import multiwriter --hidden-import lxml --hidden-import pypdf --hidden-import cryptography --hidden-import markdown --hidden-import markdown.extensions --hidden-import markdown.extensions.tables --hidden-import markdown.extensions.fenced_code --hidden-import markdown.extensions.toc --collect-submodules markdown.extensions --hidden-import pybtex --hidden-import pybtex.database --hidden-import pybtex.database.input.bibtex --hidden-import pybtex.database.output.bibtex --collect-submodules pybtex.database --collect-data pybtex --hidden-import plotly --hidden-import plotly.graph_objects --collect-data plotly %EXCLUDES% run.py
if errorlevel 1 exit /b 1

echo === Build Complete! Executable is located in dist\Multi-Writer\Multi-Writer.exe ===
endlocal
