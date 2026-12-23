"""
Multi-Writer — Desktop Writing Studio Package Root
==============================================================================
Module:       multi_writer
Layer:        Desktop UI — Multi-Writer Studio Root
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (subpackages loaded lazily on demand)

Purpose:
    Top-level package marker for the Multi-Writer offline academic, technical,
    and creative writing studio uniting InkFlow, Folio Canvas, Typeset Studio,
    QuillBinder, SlideCraft, PressForge, SceneScript, FormCast, ArcBoard,
    FractalPlan, CastBook, ProsePulse, GridCalc, LabBench, QueryForge, DataLoom,
    StatLens, VectorPlot, FlowSketch, TabulaPress, MetricBoard, CiteVault,
    PageLens, StyleGuard, LocalMuse, Atlas Explorer, OmniSync, ChronoDiff,
    CipherGate, SafeLedger, ShieldScan, and CareKit.

Security & Rootless Invariants:
    - Zero eager GUI, network, or scientific imports at package load time so
      headless CLI workflows and startup probes stay fast and side-effect-free.

Key Exports:
    - `__version__`
"""

__version__ = "1.4.0"
