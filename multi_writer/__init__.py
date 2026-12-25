"""
Multi-Writer — Desktop Writing Studio Package Root
==============================================================================
Module:       multi_writer
Layer:        Desktop UI — Multi-Writer Studio Root
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (subpackages loaded lazily on demand)

Purpose:
    Top-level package marker for the Multi-Writer offline academic, technical,
    and creative writing studio uniting VellumMark, CodexPage, TeXAtelier,
    BookSpine, PodiumStage, Bookwright, CueSheet, BlueprintShelf, ThreadLine,
    SeedOutline, PersonaIndex, CadenceMeter, CellMatrix, KernelPad, StrataSQL, NodeStream,
    InferLab, ChromaPlot, Schematica, Tabularium, ScoreGlass, BiblioDesk,
    PaperScope, Orthograph, ScribeMind, FileCompass, MirrorLink, DeltaTrace,
    KeystoneLock, AnchorWAL, SentinelScan, and HealthBeacon.

Security & Rootless Invariants:
    - Zero eager GUI, network, or scientific imports at package load time so
      headless CLI workflows and startup probes stay fast and side-effect-free.

Key Exports:
    - `__version__`
"""

__version__ = "1.4.0"
