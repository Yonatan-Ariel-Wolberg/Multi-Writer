@echo off
setlocal enabledelayedexpansion
rem ==============================================================================
rem Multi-Writer Windows Standalone Executable Build Script
rem Packages Multi-Writer.exe with bundled icons and dual-engine modules.
rem NOTE: PyQt6/PyQt6-WebEngine desktop bundles carry GPLv3 obligations.
rem ==============================================================================

echo === Multi-Writer Windows Build Script ===
python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
python -m pip install pyinstaller
if errorlevel 1 exit /b 1

if not exist "icon.ico" (
    python scripts\generate_icons.py
    if errorlevel 1 exit /b 1
)

set EXCLUDES=--exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtTest

echo Packaging standalone binary with PyInstaller...
pyinstaller --clean --noconfirm --noconsole --windowed --name "Multi-Writer" --icon "icon.ico" --add-data "multi_writer\ui\assets;multi_writer\ui\assets" --add-data "icon.png;." --hidden-import PyQt6.QtCore --hidden-import PyQt6.QtGui --hidden-import PyQt6.QtWidgets --hidden-import PyQt6.QtNetwork --hidden-import PyQt6.QtPrintSupport --hidden-import PyQt6.QtSvg --hidden-import PyQt6.QtSvgWidgets --hidden-import PyQt6.QtWebChannel --hidden-import PyQt6.QtWebEngineCore --hidden-import PyQt6.QtWebEngineWidgets --hidden-import multi_writer --hidden-import multiwriter --hidden-import lxml --hidden-import pypdf --hidden-import cryptography %EXCLUDES% run.py
if errorlevel 1 exit /b 1

echo === Build Complete! Executable is located in dist\Multi-Writer\Multi-Writer.exe ===
endlocal
