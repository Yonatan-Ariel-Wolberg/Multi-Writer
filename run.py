#!/usr/bin/env python3
"""
Multi-Writer — Desktop Studio Convenience Launcher
======================================================================
Module:       run.py
Layer:        Packaging & Scripts
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (sys, os); delegates to multi_writer.app

Purpose:
    Provides a zero-install top-level entry script (`python3 run.py [project_dir]`)
    and PyInstaller build target that bootstraps the repository root onto
    `sys.path` before launching the Multi-Writer desktop GUI.

Key Invariants & Design Notes:
    - Prepends the script directory to `sys.path` so editable/source launches and
      PyInstaller `--onedir` bundles always resolve the local `multi_writer` tree.
    - Contains zero GUI imports at module scope so static tooling and PyInstaller
      analysis keep startup deterministic and PySide6-first via `qt_compat`.
"""

import sys
import os

# Prepend repository/bundle root so `multi_writer` resolves ahead of site-packages
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from multi_writer.app import main

if __name__ == "__main__":
    main()
