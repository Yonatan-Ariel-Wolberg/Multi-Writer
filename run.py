#!/usr/bin/env python3
"""
Multi-Writer — HealthBeacon: Desktop Studio Convenience Launcher
==============================================================================
Module:       run.py
Layer:        Packaging & Scripts — HealthBeacon Launcher
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (sys, os); delegates to `multi_writer.app`

Purpose:
    Provides a zero-install top-level entry script (`python3 run.py [project_dir]`)
    and PyInstaller `--onedir` build target that prepends the repository root
    to `sys.path` before launching the Multi-Writer desktop studio.

Security & Rootless Invariants:
    - Strictly rootless user-space launcher; resolves the local `multi_writer`
      tree ahead of global site-packages without modifying system paths.
    - Contains zero GUI imports at module scope so static analysis and
      PyInstaller keep startup deterministic and LGPLv3 `PySide6`-first via
      `qt_compat`.

Key Exports:
    - Delegates directly to `multi_writer.app.main`
"""

import sys
import os

# Prepend repository/bundle root so `multi_writer` resolves ahead of site-packages
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from multi_writer.app import main

if __name__ == "__main__":
    main()
