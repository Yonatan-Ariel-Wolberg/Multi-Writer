# Changelog

All notable changes to **Multi-Writer** are documented in this file.

## [Unreleased] — Wave 5 Academic Consistency & Verified Backups

### Added
- **Cross-Chapter Terminology, Acronym & Label Consistency Auditor (`multi_writer/analysis/terminology_auditor.py`):** Detects undefined acronyms, used-before-definition & multi-chapter re-expansions, mixed UK/US spelling drift (plus explicit `en-GB` / `en-US` locks), hyphenation drift, and duplicate `\label{}` / dangling `\ref{}` links across entire projects (`Ctrl+K -> Cross-Chapter Terminology, Acronym & Label Audit`).
- **SHA-256 Verified Portable Project Backup & Restore (`multi_writer/core/project_backup.py`):** Atomic `.mwbackup.zip` creation excluding ephemeral `.multiwriter.lock` & `.recovery/` files, with fail-closed SHA-256 manifest + Zip-Slip verification before restore (`Ctrl+K -> Export Verified Portable Backup`).
- **Live Reading & Presentation Speaking Time Metrics:** Desktop status bar and Web Studio PWA preview now show live silent reading (~230 wpm) and viva/presentation speaking (~130 wpm) estimates alongside word and character counts, plus live browser UK/US & acronym auditing.

## [1.4.0] — 2026-12-23 (Waves 1–4 Hardening & Studio Polish)

### Added
- **Multi-Turn Offline AI Copilot (`Wave 4`):** Bounded multi-turn conversation history (`conversation_history`) for Eco-Mode `2048`-ctx follow-up prompts, plus 1-click **Insert to Editor** (`insert_response_requested`) and **Clear History** controls in `AntigravityDock`.
- **Live Intra-Document Outline Navigator (`Wave 4`):** Pure-Python Markdown & LaTeX heading extractor (`multi_writer/ui/document_outline.py`) embedded beneath the Project Binder and indexed into the `Ctrl+K` Command Palette for instant line-level jumps across long theses and manuscripts.
- **Read-Only Project Health Self-Check (`Wave 4`):** One-click integrity audit (`multi_writer/core/project_health.py`, `Ctrl+K -> Project Health`) checking backing `.txt` files, orphaned files, advisory lock state, pending recovery drafts, snapshot footprint, unresolved `[[Wikilinks]]`, missing BibTeX keys, PDF engines, and Strict Air-Gap status.
- **Token-by-Token Offline AI Streaming & Grounded BM25 RAG Citations (`Wave 3`):** Incremental NDJSON/SSE streaming with cooperative **⏹ Stop** mid-stream cancellation and explicit BM25 source attribution (`rag_sources`).
- **Rootless Bundled Tectonic (MIT) & Typst (Apache-2.0) PDF Engine Support (`Wave 3`):** Unified `tex_bundle/` discovery across `discover_tex_engines()`, `OfflinePDFCompiler`, and `TypstExporter`, plus `scripts/bundle_tex_engines.py` with fail-closed SHA-256 verification and clean `tex_bundle` removal across Windows/macOS/Linux uninstallers.
- **Reproducible Exact-Pinned Lockfile (`Wave 3`):** Added `requirements.lock` and stdlib-only `scripts/verify_lockfile.py` wired into CI and release workflows.
- **Theme-Adaptive Multi-Writer Logo & Icon (`Wave 2`):** Dynamic fountain-pen emblem synced across Warm Paper (Light), Midnight Slate (Dark), and Book Sepia for desktop window/taskbar icons, Activity Rail badge, Web Studio navbar/preview rail, and browser favicon.
- **Structured Rotating Diagnostic Logs (`Wave 2`):** Local rotating file logger (`multi_writer/core/logging_utils.py`) replacing silent exception swallows across core and shell modules.
- **Data-Safety & Air-Gap Locks (`Wave 1`):** Lossless 5-way LaTeX/Markdown/Word/Scrivenings/Viewer sync preserving undo stacks, `.multiwriter.lock` multi-window lock with stale-PID reclamation, external-edit SHA-256 conflict backup snapshots, and fail-closed `StrictAirGapPolicy`.
- **Warm Paper Light Default, Minimalist Chrome (`Ctrl+Shift+M`) & `Ctrl+K` Command Palette:** Default light editorial palette and Full Interactive Desktop UI Preview on GitHub Pages with live client-side Readability, Pivot, Goal Seek, Mail Merge, and LaTeX engines (zero fake `alert()` dialogs).

### Changed
- **Modular UI Architecture (`Wave 2`):** Decomposed `multi_writer/ui/main_window.py` by extracting `headless_qt.py`, `command_palette.py`, and `studio_dialogs.py` (`-2,100+` LOC in `main_window.py`) while maintaining 100% backwards-compatible re-exports.
- **Clean Package Boundaries (`Wave 2`):** Broke circular `multiwriter -> multi_writer` top-level import, routed UI compilation through `multi_writer.export.dual_engine`, unified 3-theme parity across all 8 sub-widgets and 6 dialogs, and quarantined `nextgen/` via `nextgen/STATUS.md`.

## [1.3.1] — 2026-12-22
- Official LGPLv3 `PySide6` commercial-safe desktop runtime, pure Apache-2.0 `smollm2:1.7b` bundled offline AI, fail-closed SHA-256 rootless installers (`install.ps1` / `install.sh`), SLSA Build Provenance attestations, SPDX 2.3 SBOM, and ClamAV release scanning.
