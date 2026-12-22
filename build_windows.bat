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
rem     THIRD_PARTY_NOTICES.md is bundled alongside the executable.
rem   - Uses explicit PySide6 hidden imports to retain WebEngine without bloat.
rem ==============================================================================

echo === Multi-Writer Windows Build Script (LGPLv3 PySide6) ===
rem Install runtime dependencies and PyInstaller into the active Python environment
python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
python -m pip install pyinstaller
if errorlevel 1 exit /b 1

rem Generate multi-resolution icon.ico if missing from a fresh checkout
if not exist "icon.ico" (
    python scripts\generate_icons.py
    if errorlevel 1 exit /b 1
)

rem Exclude unused Qt hardware/test modules and strictly block GPLv3 PyQt6
set EXCLUDES=--exclude-module PySide6.QtBluetooth --exclude-module PySide6.QtSensors --exclude-module PySide6.QtNfc --exclude-module PySide6.QtTest --exclude-module PyQt6

echo Packaging standalone --onedir binary with PyInstaller (LGPLv3 PySide6)...
rem Windows PyInstaller --add-data uses semicolon (;) path separators and --onedir layout
pyinstaller --clean --noconfirm --noconsole --windowed --name "Multi-Writer" --icon "icon.ico" --add-data "multi_writer\ui\assets;multi_writer\ui\assets" --add-data "icon.png;." --add-data "THIRD_PARTY_NOTICES.md;." --hidden-import PySide6.QtCore --hidden-import PySide6.QtGui --hidden-import PySide6.QtWidgets --hidden-import PySide6.QtNetwork --hidden-import PySide6.QtPrintSupport --hidden-import PySide6.QtSvg --hidden-import PySide6.QtSvgWidgets --hidden-import PySide6.QtWebChannel --hidden-import PySide6.QtWebEngineCore --hidden-import PySide6.QtWebEngineWidgets --hidden-import multi_writer --hidden-import multiwriter --hidden-import lxml --hidden-import pypdf --hidden-import cryptography %EXCLUDES% run.py
if errorlevel 1 exit /b 1

echo === Build Complete! Executable is located in dist\Multi-Writer\Multi-Writer.exe ===
endlocal
