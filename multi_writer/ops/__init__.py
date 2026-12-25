"""
Multi-Writer — HealthBeacon Operations & Rootless Runtime Bootstrapping Package
==============================================================================
Module:       multi_writer.ops
Layer:        Operations — Rootless TeX/Typst & Local AI Runtime Bootstrapper
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only
"""

from __future__ import annotations

from .bootstrap import (
    AI_BACKENDS,
    DETECTED_RUNTIMES,
    TEX_ENGINES,
    BootstrapError,
    BootstrapOptInError,
    BootstrapVerificationError,
    RuntimeBootstrapper,
    markdown_to_typst,
)

__all__ = [
    "DETECTED_RUNTIMES",
    "TEX_ENGINES",
    "AI_BACKENDS",
    "BootstrapError",
    "BootstrapOptInError",
    "BootstrapVerificationError",
    "RuntimeBootstrapper",
    "markdown_to_typst",
]
