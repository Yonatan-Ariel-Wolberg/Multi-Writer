"""
Multi-Writer — Canonical 32-Module Unique Naming Registry
=========================================================
Module:       multi_writer.core.module_registry
Layer:        Core — Taxonomy & Brand Integrity
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`dataclasses`, `typing`)

Purpose:
    Declares the authoritative registry of all 32 unique proprietary
    Multi-Writer studio modules, guaranteeing 0% name overlap with sister
    tools (such as `hey-ho`) and zero third-party competitor module names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class StudioModuleSpec:
    """Immutable specification of a unique Multi-Writer module."""

    index: int
    name: str
    category: str
    formats: str
    summary: str
    tab_id: Optional[str] = None
    core_academic: bool = False


MULTI_WRITER_MODULES: Tuple[StudioModuleSpec, ...] = (
    # 1. Core Writing & Publishing (8)
    StudioModuleSpec(1, "VellumMark", "Core Writing & Publishing", ".md, .markdown, .txt", "Live Markdown & LaTeX math authoring with split preview and typewriter mode", "editor", True),
    StudioModuleSpec(2, "CodexPage", "Core Writing & Publishing", ".docx, .dotx, .odt, .rtf, .doc", "Paginated Word & LibreOffice layout, Track Changes, comments, and pure-Python OLE2 reader", "docx", False),
    StudioModuleSpec(3, "TeXAtelier", "Core Writing & Publishing", ".tex, .ltx, .zip, .pdf, .docx", "Multi-file LaTeX & Overleaf dual-engine PDF <-> Word DOCX parity compiler", "latex", True),
    StudioModuleSpec(4, "BookSpine", "Core Writing & Publishing", ".scriv, .md, .txt", "Hierarchical project binder, corkboard index cards, outliner, and Scrivenings compiler", "corkboard", False),
    StudioModuleSpec(5, "PodiumStage", "Core Writing & Publishing", ".pptx, .potx, Beamer .tex, HTML", "Presentation slide studio with speaker notes, pacing metrics, and Beamer export", "slides", False),
    StudioModuleSpec(6, "Bookwright", "Core Writing & Publishing", ".epub, .pdf, .typ", "EPUB 3 publishing, PDF/A-2b preflight, print spine geometry, and Typst export", None, False),
    StudioModuleSpec(7, "CueSheet", "Core Writing & Publishing", ".fountain", "Fountain screenplay and stageplay parser with HTML and PDF pagination preview", None, False),
    StudioModuleSpec(8, "BlueprintShelf", "Core Writing & Publishing", ".md, .tex, .docx, .csv, .json", "50 commercially-safe multi-format templates plus batch mail-merge engine", None, False),
    # 2. Long-Form Narrative & Fiction (4)
    StudioModuleSpec(9, "ThreadLine", "Long-Form Narrative & Fiction", ".json, .md", "2D plotline swimlanes, story beats, and chronological continuity detector", "plottr", False),
    StudioModuleSpec(10, "SeedOutline", "Long-Form Narrative & Fiction", ".json, .md", "Guided 10-step iterative narrative architecture wizard", "snowflake", False),
    StudioModuleSpec(11, "PersonaIndex", "Long-Form Narrative & Fiction", ".yw7, .json", "Character dossiers, world/series bible, and dialogue tracker", "chapters", False),
    StudioModuleSpec(12, "CadenceMeter", "Long-Form Narrative & Fiction", ".md, .tex, .docx", "Manuscript analytics, readability cadence curves, and sprint goal tracking", None, False),
    # 3. Data, Computation & Publication Visuals (9)
    StudioModuleSpec(13, "CellMatrix", "Data, Computation & Visuals", ".xlsx, .ods, .csv, .tsv", "Multi-sheet formula workbook with spill arrays and spreadsheet export", "datastudio", True),
    StudioModuleSpec(14, "KernelPad", "Data, Computation & Visuals", ".ipynb, .py, .R", "Offline stateful Python, R, and SQL reactive notebook studio", "notebook", False),
    StudioModuleSpec(15, "StrataSQL", "Data, Computation & Visuals", ".sqlite, .db, .parquet", "Strictly read-only SQLite and Parquet query engine with DoS protection", "datastudio", True),
    StudioModuleSpec(16, "NodeStream", "Data, Computation & Visuals", ".csv, .tsv, .xlsx, .json", "Visual node-based ETL transformation and analytical DAG pipeline", "knime", False),
    StudioModuleSpec(17, "InferLab", "Data, Computation & Visuals", ".csv, .tsv, .xlsx, .sqlite", "Offline biostatistics, regression, ANOVA, PCA, and linear optimization engine", "datastudio", False),
    StudioModuleSpec(18, "ChromaPlot", "Data, Computation & Visuals", ".svg, .pdf, .png", "Okabe-Ito publication vector figures, SVG annotator, and 7 physical media presets", "datastudio", True),
    StudioModuleSpec(19, "Schematica", "Data, Computation & Visuals", ".svg, .pdf, .png, .mmd", "9 geometric SmartArt layouts and offline 6-family Mermaid diagram compiler", None, False),
    StudioModuleSpec(20, "Tabularium", "Data, Computation & Visuals", ".tex, .docx, .md, .csv", "Visual complex Booktabs LaTeX and native OOXML publication table compiler", "assetshelf", False),
    StudioModuleSpec(21, "ScoreGlass", "Data, Computation & Visuals", ".html, .svg, .json", "Zero-CDN offline interactive KPI cards and analytical dashboard builder", None, False),
    # 4. Research, Language & Offline AI (4)
    StudioModuleSpec(22, "BiblioDesk", "Research, Language & Offline AI", ".bib, .ris, .sqlite, .json", "Offline reference manager, BibTeX deduplication, and CSL 1.0.2 formatter", "zotero", True),
    StudioModuleSpec(23, "PaperScope", "Research, Language & Offline AI", ".pdf, .json, .md", "Pure-Python PDF toolkit (merge/split/rotate/stamp/annotate/scrub) and PDF reader", None, False),
    StudioModuleSpec(24, "Orthograph", "Research, Language & Offline AI", ".md, .tex, .docx, .txt", "Offline spelling, grammar, 5-locale dialect lock, terminology audit, and 536-symbol typography", None, False),
    StudioModuleSpec(25, "ScribeMind", "Research, Language & Offline AI", "All formats + ai_skills/*.md", "66 auto-routed offline AI skills with Turbo-Eco q8_0 and Zero-LLM deterministic fallback", None, False),
    # 5. Security, Sync, Versioning & Operations (7)
    StudioModuleSpec(26, "FileCompass", "Security, Sync & Operations", "26 routed extensions", "Jailed project file explorer, universal importer, and Ctrl+K command palette", None, False),
    StudioModuleSpec(27, "MirrorLink", "Security, Sync & Operations", ".mwreview, .md, .docx, .tex", "Live 5-way cross-editor synchronization, 3-way merge, and local LAN review", None, False),
    StudioModuleSpec(28, "DeltaTrace", "Security, Sync & Operations", ".git, .md, .tex, .docx", "Side-by-side visual manuscript diff viewer and hardened local Git panel", "diff", False),
    StudioModuleSpec(29, "KeystoneLock", "Security, Sync & Operations", ".mwvault, .mw_access.gate.json", "600k PBKDF2-HMAC-SHA256 project password gate and HKDF/AES-EtM encrypted vault", None, False),
    StudioModuleSpec(30, "AnchorWAL", "Security, Sync & Operations", ".mw_journal.wal.json, .zip", "Atomic write-ahead transaction journal, crash recovery, and verified backups", None, False),
    StudioModuleSpec(31, "SentinelScan", "Security, Sync & Operations", "All project & export files", "Air-gap enforcement, POPIA/PHI privacy preflight, and anti-phishing scanner", None, False),
    StudioModuleSpec(32, "HealthBeacon", "Security, Sync & Operations", "CLI, GUI Wizards, .sh, .ps1", "Environment diagnostics (MW-E001..E020), rootless setup wizards, and 6-language i18n", None, False),
)

MULTI_WRITER_MODULE_NAMES: Tuple[str, ...] = tuple(m.name for m in MULTI_WRITER_MODULES)
MULTI_WRITER_MODULES_BY_NAME: Dict[str, StudioModuleSpec] = {m.name: m for m in MULTI_WRITER_MODULES}


def list_module_names() -> List[str]:
    """Return all 32 unique Multi-Writer module names in canonical order."""
    return list(MULTI_WRITER_MODULE_NAMES)


__all__ = [
    "StudioModuleSpec",
    "MULTI_WRITER_MODULES",
    "MULTI_WRITER_MODULE_NAMES",
    "MULTI_WRITER_MODULES_BY_NAME",
    "list_module_names",
]
