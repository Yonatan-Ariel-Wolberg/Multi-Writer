@echo off
rem ==============================================================================
rem Multi-Writer Windows Standalone Executable Build Script
rem Packages Multi-Writer.exe with bundled icon and optimized lightweight footprint.
rem ==============================================================================

echo === Multi-Writer Windows Build Script ===
python -m pip install -r requirements.txt
python -m pip install pyinstaller

set EXCLUDES=--exclude-module PyQt6.QtQuick --exclude-module PyQt6.QtQml --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtTest

echo Packaging standalone binary with PyInstaller...
pyinstaller --noconsole --windowed --name "Multi-Writer" --icon "icon.ico" --add-data "multi_writer\ui\assets;multi_writer\ui\assets" --collect-all PyQt6 --hidden-import multi_writer %EXCLUDES% run.py

echo === Build Complete! Executable is located in dist\Multi-Writer\Multi-Writer.exe ===
pause
