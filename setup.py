"""
Multi-Writer — HealthBeacon: Setuptools Packaging Mirror
==============================================================================
Module:       setup.py
Layer:        Packaging & Scripts — Build Metadata
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: setuptools

Purpose:
    Mirrors the canonical PEP 621 metadata in `pyproject.toml` for editable
    installs and packaging tools invoking `setup.py`, exposing both the desktop
    studio (`multi-writer`) and dual-engine compiler CLI (`multiwriter`).

Security & Rootless Invariants:
    - Official `gui` and `full` extras pin LGPLv3 `PySide6` + `PySide6-Addons`
      for commercial-safe dynamic linking with zero strong-copyleft defaults.
    - Bundles both `multi_writer*` and `multiwriter*` packages plus offline
      local UI assets (`ui/assets/*`) for rootless user-space installs.

Key Exports:
    - `setup(...)` setuptools distribution specification
"""

from setuptools import find_packages, setup

# NOTE: pyproject.toml is the canonical PEP 621 package specification.
# This setup.py mirrors pyproject.toml for backwards compatibility with legacy tooling.
setup(
    name="multi-writer",
    version="1.4.0",
    description=(
        "Offline Academic & Creative Writing Studio and Dual-Engine LaTeX PDF <-> "
        "Native Microsoft Word OpenXML (DOCX) Framework"
    ),
    author="Yonatan Ariel Wolberg",
    license="Proprietary (All Rights Reserved — Copyright (c) 2026 Yonatan Ariel Wolberg)",
    packages=find_packages(include=["multiwriter*", "multi_writer*"]),
    include_package_data=True,
    package_data={"multi_writer": ["ui/assets/*"]},
    python_requires=">=3.9",
    install_requires=[
        "python-docx>=0.8.11",
        "pypdf>=3.0.0",
        "Pillow>=8.0.0",
        "lxml>=4.9.0",
    ],
    extras_require={
        # Official commercial-safe desktop GUI (PySide6 / PySide6-Addons — LGPLv3 dynamic linking).
        "gui": [
            "PySide6>=6.6.0",
            "PySide6-Addons>=6.6.0",
            "cryptography>=42.0.0",
            "defusedxml>=0.7.1",
            "pybtex>=0.24.0",
            "markdown>=3.5.0",
        ],
        # Optional legacy developer fallback ONLY (PyQt6 / PyQt6-WebEngine are GPLv3).
        "pyqt6": [
            "PyQt6>=6.4.0",
            "PyQt6-WebEngine>=6.4.0",
            "cryptography>=42.0.0",
            "defusedxml>=0.7.1",
            "pybtex>=0.24.0",
            "markdown>=3.5.0",
        ],
        "security": [
            "cryptography>=42.0.0",
            "defusedxml>=0.7.1",
        ],
        "analytics": [
            "numpy>=1.24.0",
            "scipy>=1.10.0",
            "duckdb>=0.10.0",
            "plotly>=5.18.0",
        ],
        "nlp": [
            "language-tool-python>=2.7.1",
            "spacy>=3.7.0",
        ],
        "dev": [
            "pytest>=8.0.0",
            "pytest-cov>=5.0.0",
            "ruff>=0.4.0",
            "bandit>=1.7.8",
        ],
        "full": [
            "PySide6>=6.6.0",
            "PySide6-Addons>=6.6.0",
            "cryptography>=42.0.0",
            "defusedxml>=0.7.1",
            "pybtex>=0.24.0",
            "markdown>=3.5.0",
            "numpy>=1.24.0",
            "scipy>=1.10.0",
            "duckdb>=0.10.0",
            "plotly>=5.18.0",
        ],
    },
    entry_points={
        "console_scripts": [
            "multi-writer=multi_writer.app:main",
            "multiwriter=multiwriter.cli:main",
        ],
    },
)
