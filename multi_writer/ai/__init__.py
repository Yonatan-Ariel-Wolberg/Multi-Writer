"""
Multi-Writer Offline AI & Heuristic Intelligence Module.
Provides lightweight, local AI model integration (Ollama / llama.cpp / local endpoints)
with pure Python offline heuristic fallbacks for entity extraction, dialogue tracking,
and manuscript structural splitting.
"""

from .offline_ai import OfflineAIEngine, LocalAIConfig, AIAnalysisResult

__all__ = [
    "OfflineAIEngine",
    "LocalAIConfig",
    "AIAnalysisResult"
]
