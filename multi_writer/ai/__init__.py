"""
Multi-Writer — Offline AI Package Entrypoint
======================================================================
Module:       multi_writer.ai
Layer:        AI Engine
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: multi_writer.ai.offline_ai (stdlib only)

Purpose:
    Exposes the primary offline AI orchestration classes (`OfflineAIEngine`,
    `LocalAIConfig`, `AIAnalysisResult`) for Multi-Writer UI docks and workflows.
    Keeps package import lightweight and headless-safe by re-exporting only the
    core client facade without spawning daemons or importing Qt bindings.

Key Invariants & Design Notes:
    - Package import is strictly pure-Python and offline-safe (zero network
      probes, subprocess spawns, or filesystem mutations at import time).
    - Runtime management (`ManagedOllamaRuntime`), context aggregation
      (`ProjectContextBuilder`), and skill registry (`SkillRegistry`) stay in
      dedicated submodules to avoid circular imports across layers.
"""

from .offline_ai import OfflineAIEngine, LocalAIConfig, AIAnalysisResult

# Re-export only the stable client facade so callers do not eagerly couple to runtime internals.
__all__ = [
    "OfflineAIEngine",
    "LocalAIConfig",
    "AIAnalysisResult"
]
