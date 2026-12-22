"""
Multi-Writer — Desktop Writing Studio Package Root
======================================================================
Module:       multi_writer
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (subpackages loaded on demand)

Purpose:
    Top-level package marker for the Multi-Writer offline academic and creative
    writing studio, uniting Scrivener-style binder authoring, Overleaf LaTeX,
    Markdown, DOCX, Zotero/Mendeley citations, Plottr, Data Studio, and local AI.

Key Invariants & Design Notes:
    - Deliberately avoids eager GUI or scientific imports at package import time
      so headless CLI workflows, tests, and startup probes stay sub-100ms fast.
    - Exposes `__version__` for runtime introspection without Qt dependencies.
"""

__version__ = "1.3.0"
