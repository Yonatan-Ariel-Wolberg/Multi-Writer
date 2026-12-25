"""
Multi-Writer — ScribeMind: Offline AI Package Entrypoint
==============================================================================
Module:       multi_writer.ai
Layer:        AI Engine — ScribeMind
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: `multi_writer.ai.offline_ai` (stdlib only)

Purpose:
    Exposes the primary ScribeMind offline AI orchestration classes
    (`OfflineAIEngine`, `LocalAIConfig`, `AIAnalysisResult`) for Multi-Writer
    UI docks and editorial workflows while keeping package import lightweight.

Security & Rootless Invariants:
    - Strictly pure-Python, offline-safe, and side-effect-free on import (zero
      network probes, daemon spawns, or filesystem mutations).
    - Heavy runtime management (`ManagedOllamaRuntime`), context aggregation
      (`ProjectContextBuilder`), and skill registry (`SkillRegistry`) reside in
      submodules to prevent circular imports.

Key Exports:
    - `OfflineAIEngine`, `LocalAIConfig`, `AIAnalysisResult`
"""

from .offline_ai import OfflineAIEngine, LocalAIConfig, AIAnalysisResult

# Re-export only the stable client facade so callers do not eagerly couple to runtime internals.
__all__ = [
    "OfflineAIEngine",
    "LocalAIConfig",
    "AIAnalysisResult"
]
