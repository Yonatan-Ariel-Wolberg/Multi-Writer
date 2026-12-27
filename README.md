# Multi-Writer v1.4.4

> **Offline-First Academic, Scientific, Technical & Creative Writing Studio and Dual-Engine LaTeX PDF ↔ Native ISO/IEC 29500 `.docx` Framework**
> *32 proprietary offline modules, 65 auto-routed `ScribeMind` AI skills, 50 `BlueprintShelf` templates, 536/506 cross-editor symbols (including Hebrew, Niqqud & Rashi script), 9 `Schematica` SmartArt layouts, 7 `ChromaPlot` physical print presets (Business Card → ISO A0 Poster), pure-Python `PaperScope` PDF Toolkit, bidirectional multiline `<m:eqArr>` OMML equations, and 100% rootless user-space security.*

[![CI](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/actions/workflows/ci.yml/badge.svg)](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/actions/workflows/ci.yml)
[![Cross-OS Certification](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/actions/workflows/ci-cross-os.yml/badge.svg)](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/actions/workflows/ci-cross-os.yml)
[![CodeQL](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/actions/workflows/codeql.yml/badge.svg)](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/Yonatan-Ariel-Wolberg/Multi-Writer)](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/releases/latest)

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![Tests: 1,110/1,110 PASS](https://img.shields.io/badge/Tests-1%2C110%2F1%2C110%20PASS-brightgreen.svg)](#testing--verification)
[![OpenXML ISO/IEC 29500](https://img.shields.io/badge/OpenXML-ISO%2FIEC%2029500-green.svg)](https://www.iso.org/standard/71691.html)
[![Proprietary — All Rights Reserved (Zero-GPL Deps: LGPLv3 + MIT + Apache-2.0)](https://img.shields.io/badge/License-Proprietary%20%28All%20Rights%20Reserved%29-blue.svg)](LICENSE)
[![Rootless & Air-Gapped](https://img.shields.io/badge/Security-Rootless%20%7C%20600k%20PBKDF2%20%7C%20WAL-0ea5e9.svg)](docs/SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md)
[![Web Studio PWA](https://img.shields.io/badge/Web%20Studio-Offline%20PWA-indigo.svg)](https://yonatan-ariel-wolberg.github.io/Multi-Writer/)

Multi-Writer is a **100% offline-first, air-gapped, strictly rootless** writing, analytics, publishing, and document-engineering workstation built for doctoral candidates, researchers, engineers, clinicians, policy authors, and novelists. It unifies long-form manuscript drafting, reproducible dual-engine `.tex` PDF ↔ native ISO/IEC 29500 `.docx` compilation, tabular/statistical computation, publication-grade multi-scale vector graphics, bibliographic & PDF management, and RAM-capped local AI inside a single zero-telemetry studio.

---

## Documentation Suite

| Document | Scope |
|---|---|
| **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** | System architecture, 3-pillar layout (`multiwriter/`, `multi_writer/`, `web_studio/`), Dual-Engine & multiline `<m:eqArr>` OMML pipeline, `MirrorLink` & `AnchorWAL` WAL design, `ScribeMind` Turbo-Eco architecture, and honest `nextgen/` prototype status |
| **[docs/USER_GUIDE.md](docs/USER_GUIDE.md)** | End-to-end author manual: rootless installation & clean uninstall, Focus Presets & themes, writing/narrative/data/research/AI workflows, Hebrew/Niqqud/Rashi picker, `Schematica` SmartArt, `ChromaPlot` Business Card → ISO A0, and `PaperScope` PDF Toolkit |
| **[docs/MODULES_REFERENCE.md](docs/MODULES_REFERENCE.md)** | Complete encyclopedia of all **32** proprietary modules mapped to live source paths, all **65** `ScribeMind` skills (Suites A–K), all **50** `BlueprintShelf` templates, all **15** symbol categories & **4** SIL OFL Hebrew fonts, **9** `Schematica` layouts, and **7** `ChromaPlot` media |
| **[docs/CLI_AND_API_REFERENCE.md](docs/CLI_AND_API_REFERENCE.md)** | Full CLI flag reference (`multiwriter`, `multi-writer`, `doctor`, installers, uninstallers, build/audit scripts) and programmatic Python API cookbook |
| **[docs/SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md](docs/SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md)** | Rootless enforcement, `KeystoneLock`, `AnchorWAL`, `SentinelScan`, `HealthBeacon` (`MW-E001`–`MW-E020`), supply-chain verification, and operational troubleshooting |
| **[docs/CRYPTO_SECURITY_SPEC.md](docs/CRYPTO_SECURITY_SPEC.md)** | Formal cryptographic specification (`MWVAULT1` binary format, 600,000-iteration PBKDF2-HMAC-SHA256, RFC 5869 HKDF-SHA256, AES-256-GCM AEAD, NIST/RFC test vectors, threat model) |
| **[SECURITY.md](SECURITY.md)** & **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)** | Vulnerability disclosure, SLSA/SBOM/ClamAV download verification, and commercial LGPLv3/MIT/Apache-2.0/BSD license attributions |

---

## Proprietary 32-Module Suite

All Multi-Writer capabilities are organized into **32** proprietary modules across five workspaces (file extensions below indicate import/export format compatibility only):

### 1. Core Writing & Publishing (8 Modules)
- **`VellumMark`** — Markdown, plain-text, and CriticMarkup drafting with slash commands, typewriter sprint mode, and live preview (`.md`, `.txt`).
- **`CodexPage`** — Rich paginated WYSIWYG editing and exact Overleaf-to-Word replication (full monograph + canonical 13-part front matter, chapters, consolidated references & appendices) with exact A4 geometry, `\onehalfspacing`, zero-reset Microsoft Word LOF/LOT via bookmark-anchored live `PAGEREF` fields, outline-free `TOC Heading`, chapter-reset `SEQ \r <n>`, Roman/Arabic page numbering, tracked changes, and pure-Python legacy OLE2 import (`.docx`, `.odt`, `.rtf`, `.doc`, `.dot`).
- **`TeXAtelier`** — Multi-file LaTeX editing, syntax/log diagnostics, SyncTeX bidirectional navigation, dual-engine PDF ↔ ISO/IEC 29500 `.docx` compilation (full + canonical 13-part split with multi-cite `\parencites` Consolidated References), bidirectional multiline `<m:eqArr>` OMML equation parity, and air-gap TeX cache packs (`.tex`, `.ltx`, `.zip`).
- **`BookSpine`** — Hierarchical manuscript binder, index-card corkboard, metadata outliner, scrivenings view, smart collections, and project compiler (`.scriv` compatible).
- **`PodiumStage`** — Presentation deck builder with transitions, speaker notes, pacing estimates, and embedded vector graphics (`.pptx`, Beamer `.tex`, HTML).
- **`Bookwright`** — Reflowable EPUB 3 export and structural validation, PDF/A-2b preflight, zero-TeX native PDF 1.4 writer, and print paperback spine/cover calculator (`.epub`, `.pdf`).
- **`CueSheet`** — Screenplay and stageplay authoring, Fountain parsing, and scene/beat breakdown (`.fountain`).
- **`BlueprintShelf`** — **50** built-in Fiction & Non-Fiction templates across **5** categories (plus **7** table templates and **7** figure templates) and batch CSV/JSON Mail Merge.

### 2. Long-Form Narrative & Fiction (4 Modules)
- **`ThreadLine`** — Multi-track chapter-vs-plotline visual timeline matrix with 6 structural templates (Three-Act, Save the Cat 15-Beat, Hero's Journey 12-Stage, Seven-Point, Story Circle, IMRaD/Thesis Arc) and chronology timeline.
- **`SeedOutline`** — Guided 10-step iterative narrative architecture wizard from one-sentence premise to scene-level beats.
- **`PersonaIndex`** — Character dossiers, locations, items, entity occurrence tracking, dialogue attribution, and scene cards (`.yw7` compatible).
- **`CadenceMeter`** — Readability metrics, word-frequency telemetry, tension/pacing curves, writing-log streaks, and deadline scheduler.

### 3. Data, Computation & Publication Visuals (9 Modules)
- **`CellMatrix`** — Sparse multi-sheet spreadsheet formula engine (AST-sandboxed, zero `eval`/`exec`) with dynamic spill arrays and export (`.xlsx`, `.csv`, `.tsv`).
- **`KernelPad`** — Offline persistent Python and R interactive notebook cells, reactive widgets, step debugger, and SVG + 600-DPI PNG figure capture (`.ipynb`).
- **`StrataSQL`** — Safe read-only SQLite browser, schema inspector, and optional DuckDB Parquet SQL studio (`.sqlite`, `.db`).
- **`NodeStream`** — Visual DAG data-cleaning and reproducible ETL pipeline builder (joins, filters, normalizers, group-by aggregations, safe math formulas).
- **`InferLab`** — Non-parametric and parametric hypothesis testing (Mann–Whitney U, Wilcoxon, Kruskal–Wallis, Fisher exact, Clopper–Pearson exact CI, multiple-testing adjustment), IRLS logistic/Poisson regression, matrix algebra, and Simplex LP optimization.
- **`ChromaPlot`** — Multi-panel publication figure composer covering **27+** scientific chart families plus 3D, offline Geo, Datashader/Hexbin, Force Networks, GRCh38 Circos, Polar, Ternary, Broken Axes, LaTeX PGFPlots & Zero-CDN XSS-safe HTML5, unified by a 4-pillar universal pipeline (`symlog`/`logit`/`log2`/`datetime` scales, SI/sci/%/fixed/date ticks, asymmetric error bars, confidence bands, shaded regions, OLS trendlines + $R^2$, significance brackets, `n=` badges, auto-repelled annotations, `inset_zoom`, redundant hatches/linestyles/markers, `legend_position`, subtitle/footnote, SVG ARIA `<title>`/`<desc>`, `transparent: true`), **7** physical medium presets (**Business Card → ISO A0 Poster**), Type-42 vector fonts (zero Type-3 bitmaps), optical legibility auditor, and effective raster DPI verifier.
- **`Schematica`** — **9** native geometric SVG SmartArt layouts (`chevron_process`, `circular_cycle`, `pyramid`, `inverted_funnel`, `venn_diagram`, `matrix_2x2`, `radial_hub`, `concentric_target`, `pillar_cards`) across **4** accessible palettes, plus **7** smart diagram families and offline Mermaid rendering.
- **`Tabularium`** — Publication table builder emitting `booktabs`, `tabularx`, `longtable`, landscape `sidewaystable`, merged cells, and repeating Word `<w:tblHeader/>` / `<w:cantSplit/>` XML.
- **`ScoreGlass`** — Interactive offline multi-chart KPI cards, control slices, and research dashboards.

### 4. Research, Language & Offline AI (4 Modules)
- **`BiblioDesk`** — Bibliographic reference library, BibTeX/RIS import and Mendeley export cleaning, deduplication, 6 built-in offline CSL styles (`apa`, `nature`, `vancouver`, `ieee`, `chicago`, `harvard`), citation-key auditing, and opt-in metadata lookup (`.bib`, `.ris`, `.sqlite`).
- **`PaperScope`** — Pure-Python commercially-safe PDF Toolkit (`MIT`, zero GPL/AGPL dependencies): merge, split, chunk, reorder/delete/rotate pages, `/Text` & `/Highlight` annotations with `BiblioDesk` highlight sync, diagonal watermarks & headers/footers/`Page X of Y` stamps, metadata edit & deep privacy scrubbing, plus local PDF reader with optional OCR hook (`.pdf`).
- **`Orthograph`** — Offline spelling, grammar, 8-category readability linter, cross-chapter terminology/acronym auditor, and UK/US dialect consistency checks.
- **`ScribeMind`** — 100% air-gapped, RAM-capped offline AI assistant featuring **65** auto-routed skills across **11 suites (Suites A–K)** + custom per-project `<project>/ai_skills/*.md`, **16 GB RAM Turbo-Eco** (`q8_0` KV cache, `keep_alive=3m`, Flash Attention), 3-tier backend auto-selection (**`mistral.rs`** / **Ollama** / **Zero-LLM** deterministic engine), and full **project-jailed interaction** (CriticMarkup tracked edits + snapshot undo).

### 5. Security, Sync, Versioning & Operations (7 Modules)
- **`FileCompass`** — Path-traversal-jailed nested project file tree with automatic format routing across **26** supported extensions.
- **`MirrorLink`** — Real-time synchronization across `VellumMark`, `CodexPage`, `TeXAtelier`, and `BookSpine`, plus 3-way Markdown merge, tamper-evident `.mwreview` review bundles, and PIN-paired private LAN sync.
- **`DeltaTrace`** — Side-by-side manuscript diff viewer, rolling snapshots, and hardened local Git integration panel.
- **`KeystoneLock`** — **600,000-iteration PBKDF2-HMAC-SHA256** + **RFC 5869 HKDF-SHA256** domain-separated project password lock (`.mw_access.gate.json` with 3-attempt free window & exponential lockout up to 300 s) and `MWVAULT1` AES-256-GCM / stdlib CTR+HMAC `.mwvault` encryption (see [docs/CRYPTO_SECURITY_SPEC.md](docs/CRYPTO_SECURITY_SPEC.md)).
- **`AnchorWAL`** — Write-Ahead Transaction Journal (`.mw_journal.wal.json`), `fsync` + `os.replace` atomic saves, automatic mid-write crash rollback, orphan `.tmp` sweeper, and verified project backups.
- **`SentinelScan`** — Pre-export privacy/secret/PII scanner (`PrivacyPreflightScanner`), phishing/homograph link detector (`scan_phishing_and_scam_links`), `StrictAirGapPolicy` (`127.0.0.1` loopback-only + discard proxy `http://127.0.0.1:9`), `HTMLSanitizer`, `PathSecurity`, and SHA-256 plugin verification.
- **`HealthBeacon`** — Offline system doctor (`python3 -m multi_writer.core.doctor`), **20** structured error codes (`MW-E001`–`MW-E020`), rootless privilege refusal guard (`enforce_rootless_unprivileged`), zero-admin optional runtime guide, and guided Install / Uninstall Wizards.

---

## Verified Key Capabilities at a Glance

| Capability Area | Verified Live Specification |
|---|---|
| **Dual-Engine Equation Parity** | Bidirectional inline (`$...$`, `\(...\)`), single-line display (`$$...$$`, `\[...\]`, `equation`), and multiline (`align`, `align*`, `aligned`, `gather`, `gather*`, `split`, `multline`, `flalign`, `subequations`, `cases`, `pmatrix`, `bmatrix`) native Word `<m:eqArr>` + `<m:aln/>` + `<m:oMathPara>` round-trip (`LaTeX ↔ DOCX`) |
| **`ScribeMind` Offline AI** | **65** built-in auto-routed skills across **11 suites (A–K)** + custom `<project>/ai_skills/*.md`; **16 GB RAM Turbo-Eco** (`kv_cache_type="q8_0"`, `keep_alive="3m"`, `OLLAMA_FLASH_ATTENTION=1`); backends: `mistral.rs` (`127.0.0.1:1234`) → `Ollama` (`127.0.0.1:11434`) → built-in **Zero-LLM** deterministic engine; full project-jailed `ManuscriptInteraction` |
| **`BlueprintShelf` Templates** | **50** templates across **5** categories (18 Journals & Academic, 7 Technical & Manuals, 9 Fiction & Screenwriting, 7 Non-Fiction & Books, 9 Professional & Correspondence) + **7** table & **7** figure templates + CSV/JSON Mail Merge |
| **Symbols, Hebrew & Fonts** | **536** Python symbols / **506** Web Studio symbols across **15** categories — including **Hebrew Letters & Punctuation** (32), **Hebrew Vowelisation (Niqqud & Vocalised)** (64), and **Hebrew Rashi Script (27 Letters)** (27) — plus **31** Python / **30** Web Studio SIL OFL 1.1 fonts including **4 SIL OFL Hebrew fonts** (`Noto Rashi Hebrew`, `Noto Serif Hebrew`, `Frank Ruhl Libre`, `Ezra SIL`) |
| **`Schematica` SmartArt & Diagrams** | **9** native geometric SVG SmartArt layouts across **4** palettes (`okabe_ito`, `viridis`, `academic_navy`, `monochrome`) + **7** `SmartDiagramEngine` families + offline Mermaid renderer |
| **`ChromaPlot` Multi-Scale Print** | **7** physical medium presets from **Business Card (`85 × 55 mm`, 3 mm bleed)** to **ISO A0 Poster (`841 × 1,189 mm`, 3 mm bleed)** with SVG physical scaling, crop/bleed marks, optical font/stroke auditing, and pure-stdlib PNG/JPEG/GIF/BMP effective DPI checker |
| **`PaperScope` PDF Toolkit** | 100% pure-Python stdlib (`MIT`, 0 GPL/AGPL libs): merge, split, chunk, reorder/delete/rotate, `/Text` & `/Highlight` annotations (`BiblioDesk` sync), watermarks/headers/footers/`Page X of Y`, metadata edit & deep privacy scrub, fail-closed `/Encrypt` refusal, `<= 100 MiB` cap |
| **Workspace Ergonomics** | **5** Focus Presets, **3** themes (`light`, `dark`, `sepia`), **6** built-in UI locales (`en`, `es`, `fr`, `de`, `ar`, `he` with RTL), **56** keyboard shortcuts across **7** categories, **26** universal import extensions (incl. pure-Python OLE2 `.doc`/`.dot`) |
| **Web Studio Offline PWA** | Deterministic zero-CDN single-file build (`scripts/build_web_studio.py` → byte-identical `docs/index.html` & `index.html`, Service Worker `sw.js`, zero `eval`/`new Function`, 100% client-side `KeystoneLock` & offline tools) |
| **Quality & Compliance** | **1,110 / 1,110 PASS** unit & integration tests (`0` failed, `0` errored, `0` skipped); **0** GPL/AGPL/PyQt6 violations across **27** CycloneDX 1.5 SBOM components |

---

## Rootless Installation & Clean Uninstall (Zero Admin Privileges)

Multi-Writer is **strictly rootless**: installers write exclusively to user-owned directories (`~/.local`, `~/Applications`, `%LOCALAPPDATA%`), refuse system-wide privilege elevation (`HealthBeacon` enforces `enforce_rootless_unprivileged`), and **fail closed by default** on `SHA256SUMS.txt` verification.

### 1. Automated Rootless Installers (macOS, Linux & Windows)
```bash
# macOS & Linux (fail-closed SHA-256 verification; installs under ~/.local or ~/Applications)
curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash

# Preview planned actions without writing to disk:
bash install.sh --dry-run

# Custom user-space directory or isolated Python .venv source build (e.g., Intel macOS / Linux ARM64):
bash install.sh --source --prefix "$HOME/.local/opt/multi-writer"
```

```powershell
# Windows 10/11 PowerShell (rootless HKCU / %LOCALAPPDATA%, zero UAC elevation)
irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1 | iex

# Dry-run preview or custom user-space directory:
.\install.ps1 -DryRun
.\install.ps1 -FromSource -Prefix "$env:LOCALAPPDATA\Multi-Writer-Custom"
```

### 2. Graphical & CLI Setup Wizard (`installer_gui.py`)
```bash
# Launch guided LGPLv3 PySide6 / tkinter Setup Wizard
python3 installer_gui.py

# Headless / terminal interactive Setup Wizard
python3 installer_gui.py --cli
```

### 3. Python Developer / Editable Installation (PEP 517 `.venv`)
```bash
git clone https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer.git
cd Multi-Writer
python3 -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

# Core MIT Dual-Engine CLI (python-docx, pypdf, Pillow, lxml)
pip install -e .

# Commercial-safe Desktop Studio GUI (LGPLv3 PySide6 + PySide6-Addons dynamic linking)
pip install -e ".[gui]"

# Optional scientific analytics (numpy, scipy, pandas, matplotlib, seaborn, duckdb, plotly)
pip install -e ".[analytics]"

# Full commercial-safe bundle (GUI + security + analytics)
pip install -e ".[full]"
```

### 4. Clean Manuscript-Safe Uninstall (`uninstall.sh`, `uninstall.ps1`, `uninstaller_gui.py`)
Every uninstaller removes binaries, shortcuts, caches, and offline AI runtime caches cleanly while **preserving user manuscripts in `Documents/Multi-Writer Projects` by default**:

```bash
# macOS & Linux — preview first, then uninstall
bash uninstall.sh --dry-run
bash uninstall.sh --yes
# Optional: preserve preferences (--keep-config) or remove manuscripts (--purge-user-data)

# Cross-platform 4-Step Graceful Uninstall Wizard (GUI or CLI JSON preview)
python3 uninstaller_gui.py
python3 uninstaller_gui.py --cli --dry-run --json
```

```powershell
# Windows PowerShell — preview first, then uninstall
powershell -ExecutionPolicy Bypass -File uninstall.ps1 -DryRun
powershell -ExecutionPolicy Bypass -File uninstall.ps1 -Yes
```

---

## Quick Start

### Dual-Engine Academic CLI (`multiwriter`)
```bash
# Build native ISO/IEC 29500 .docx from Overleaf .zip, LaTeX directory, or .tex file
multiwriter build main.tex -o output.docx --bib references.bib --title "Doctoral Thesis" --dpi 300

# Compile BOTH LaTeX PDF and native .docx from the same source and certify structural/numerical parity
multiwriter dual thesis_project.zip -o build_out --stem Thesis --pdf-engine auto --dpi 300

# Audit native OpenXML compliance (0 floating frames, repeating headers, OMML blocks, font consistency)
multiwriter audit output.docx

# Verify PDF <-> DOCX word, vocabulary, figure, table, and numeric parity
multiwriter parity build_out/Thesis.pdf build_out/Thesis.docx

# Inspect and verify 100% offline air-gap TeX compilation readiness
multiwriter tex-cache inspect
multiwriter tex-cache verify --strict
```

### Launch Desktop Studio & `HealthBeacon` System Doctor
```bash
# Launch Multi-Writer Desktop Studio (optional project directory)
python3 run.py /path/to/my_project
# or via installed console script:
multi-writer /path/to/my_project

# Run offline HealthBeacon diagnostics & zero-admin optional runtime install guide
python3 -m multi_writer.core.doctor --guide
```

### Offline Web Studio PWA
Open **[yonatan-ariel-wolberg.github.io/Multi-Writer/](https://yonatan-ariel-wolberg.github.io/Multi-Writer/)** in any modern desktop, tablet, or mobile browser, or open the locally built `docs/index.html` directly. Zero external CDN calls are made; the registered Service Worker (`sw.js`) caches the studio for full air-gapped offline use.

---

## Testing & Verification

Run the full unit & integration test suite (**1,110 / 1,110 PASS**, `0` failed, `0` errored, `0` skipped):
```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=. python3 -m unittest discover -s tests -p "test_*.py"
```

Verify Zero-GPL commercial compliance (CycloneDX 1.5 SBOM, 27 inventoried components, 0 violations) and deterministic Web Studio build integrity:
```bash
python3 scripts/audit_zero_gpl_sbom.py --check
python3 scripts/build_web_studio.py --check
```

Run computational performance & memory telemetry (`denet` when installed, stdlib `resource`+`tracemalloc` fallback):
```bash
python3 scripts/benchmark_denet.py --quick --markdown-summary
```

Run cross-OS self-certification scripts (`KeystoneLock`, `AnchorWAL` WAL crash recovery, dry-run install/uninstall):
```bash
# macOS / Linux (supports --simulate-os darwin --dry-run)
bash scripts/verify_macos.sh --dry-run

# Windows PowerShell
powershell -ExecutionPolicy Bypass -File scripts/verify_windows.ps1
```

---

## License, Supply-Chain Security & Commercial Compliance

- **Core Codebase (`multiwriter/`, `multi_writer/`, Web Studio PWA, `nextgen/` prototype):** **Proprietary — All Rights Reserved**, Copyright © 2026 **Yonatan Ariel Wolberg** ([LICENSE](LICENSE)). No copying, modification, redistribution, or commercial use is permitted without prior written permission.
- **Official Desktop GUI (`PySide6` / `PySide6-Addons` / Qt 6):** Dynamically linked under **LGPLv3** via PyInstaller `--onedir` (LGPLv3 §4(d)(1) replaceable shared libraries). GPLv3 `PyQt6` is strictly excluded from official builds and audited by `scripts/audit_zero_gpl_sbom.py --check`.
- **Supply-Chain Integrity & Malware Scanning:** Every release artifact is scanned with **ClamAV**, ships a signed **SPDX** bill of materials (`Multi-Writer-sbom.spdx.json`), publishes `SHA256SUMS.txt` checksums (verified automatically by the rootless installers unless explicitly bypassed via `--skip-checksum` on Unix or `-SkipChecksum` on PowerShell), and supports GitHub build provenance verification via `gh attestation verify`. See [SECURITY.md](SECURITY.md) for the vulnerability disclosure and verification guide.
- **Offline AI Stack:** Commercially-safe open runtimes (`mistral.rs` MIT/Apache-2.0, portable `Ollama` MIT) and verified US/EU permissive open-weight models (SmolLM2 1.7B / `smollm2:1.7b`, `smollm2:360m`, `granite3.1-dense:2b`, `phi4-mini`, `mistral:7b-instruct`, `mistral-nemo:12b`).
- Full third-party legal notices and verbatim license texts live in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and `licenses/`.

Created by **Yonatan Ariel Wolberg**.
