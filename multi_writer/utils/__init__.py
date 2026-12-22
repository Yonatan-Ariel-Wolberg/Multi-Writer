"""
Multi-Writer — Shared Utility Modules Package
======================================================================
Module:       multi_writer.utils
Layer:        Utilities / Export Infrastructure
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python standard library only

Purpose:
    Exposes shared offline utilities used across Multi-Writer's exporters and
    document builders, including the clean-room language-specific syntax
    highlighter (`syntax_highlighter.py`).

Key Invariants & Design Notes:
    - Zero external package dependencies and zero external CDN links.
    - Explicit `__init__.py` ensures `setuptools.find_packages()` bundles
      `multi_writer.utils` cleanly in wheels and source distributions.
"""

from .syntax_highlighter import (
    DARK_PALETTE,
    LANGUAGE_DISPLAY_NAMES,
    LIGHT_PALETTE,
    TOKEN_TYPES,
    build_latex_lstset_preamble,
    escape_latex_inline_code,
    format_inline_code_html,
    format_language_badge,
    highlight_to_html,
    latex_listings_language,
    latex_listings_options,
    normalize_language,
    tokenize_code,
)

__all__ = [
    "TOKEN_TYPES",
    "LIGHT_PALETTE",
    "DARK_PALETTE",
    "LANGUAGE_DISPLAY_NAMES",
    "normalize_language",
    "format_language_badge",
    "latex_listings_language",
    "latex_listings_options",
    "build_latex_lstset_preamble",
    "escape_latex_inline_code",
    "tokenize_code",
    "highlight_to_html",
    "format_inline_code_html",
]
