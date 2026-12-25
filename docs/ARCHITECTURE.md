# Multi-Writer System Architecture

**Version:** `1.4.0`
**Scope:** Production Python Dual-Engine (`multiwriter/`), Desktop & Analytical Studio (`multi_writer/`), Air-Gapped Web Studio PWA (`web_studio/` → `docs/index.html` & `index.html`), and Experimental Prototype (`nextgen/`).
**Related Documents:** [README.md](../README.md) · [MODULES_REFERENCE.md](MODULES_REFERENCE.md) · [CLI_AND_API_REFERENCE.md](CLI_AND_API_REFERENCE.md) · [CRYPTO_SECURITY_SPEC.md](CRYPTO_SECURITY_SPEC.md) · [SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md](SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md)

---

## 1. Architectural Overview

Multi-Writer v1.4.0 is structured into **three production pillars** plus one clearly isolated experimental prototype directory:

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                        MULTI-WRITER v1.4.0 PRODUCTION                        │
├──────────────────────────────────────────────────────────────────────────────┤
│ Pillar 1 — Dual-Engine Compiler & Parity Auditor (`multiwriter/`, MIT)      │
│  • Balanced-brace LaTeX AST parser (`latex_ast.py`), BibTeX resolver,       │
│    TikZ/SVG vector renderer, and hardened TeX/Tectonic/Typst compiler       │
│  • ISO/IEC 29500 native `.docx` builder (`builder.py`, `table_formatter.py`,│
│    `page_layout.py`, `styles.py`, `svg_vector.py`)                          │
│  • Bidirectional inline/display/multiline `<m:eqArr>` OMML converter        │
│  • OpenXML compliance & PDF <-> DOCX parity auditors + air-gap TeX cache    │
├──────────────────────────────────────────────────────────────────────────────┤
│ Pillar 2 — 32-Module Offline Studio (`multi_writer/`, MIT + LGPLv3 PySide6) │
│  • Core (`core/`): project model, `AnchorWAL` WAL, `KeystoneLock` crypto,    │
│    `SentinelScan`, `HealthBeacon` doctor, `BlueprintShelf` (50 templates), 536 symbols & │
│    31 SIL OFL fonts (4 Hebrew), `MirrorLink` 3-way merge & LAN sync, OLE2     │
│    `.doc`/`.dot` reader, zero-TeX native PDF 1.4, universal 26-ext importer │
│  • Writing & Narrative (`editors/`, `scrivener/`, `plottr/`, `export/`):    │
│    `VellumMark`, `CodexPage`, `TeXAtelier`, `BookSpine`, `ThreadLine`,  │
│    `SeedOutline`, `PersonaIndex`, `PodiumStage`, `Bookwright`, `CueSheet`,    │
│    `Schematica` (9 SmartArt SVG layouts + Mermaid)                          │
│  • Data & Visuals (`data_studio/`): `CellMatrix`, `KernelPad`, `StrataSQL`,   │
│    `NodeStream`, `InferLab`, `ChromaPlot` (7 physical media Card -> A0),      │
│    `Tabularium`, `ScoreGlass`, SVG annotator, Asset Shelf                 │
│  • Research & Offline AI (`references/`, `analysis/`, `ai/`): `BiblioDesk`,  │
│    `PaperScope` pure-Python PDF Toolkit, `Orthograph`, `CadenceMeter`,          │
│    `ScribeMind` (65 auto-routed skills, 16 GB Turbo-Eco, mistral.rs/Ollama/  │
│    Zero-LLM, project-jailed `ManuscriptInteraction`)                        │
│  • Desktop Shell (`ui/`): PySide6-first (`qt_compat.py`), `FileCompass`, │
│    `DeltaTrace`, `MirrorLink` mixin, Focus Presets, 3 themes, 6 UI locales    │
├──────────────────────────────────────────────────────────────────────────────┤
│ Pillar 3 — Zero-CDN Air-Gapped Web Studio PWA (`web_studio/` -> `index.html`)│
│  • Modular HTML/CSS/JS sources assembled deterministically by               │
│    `scripts/build_web_studio.py` into byte-identical `docs/index.html` and  │
│    `index.html` with Service Worker (`sw.js` == `docs/sw.js`)               │
│  • Zero external CDN links, zero `eval`/`new Function`, 506 symbols across  │
│    15 categories (Hebrew/Niqqud/Rashi), client-side `KeystoneLock` & wizards  │
└──────────────────────────────────────────────────────────────────────────────┘
```

### High-Level Component & Dataflow Diagram

```mermaid
flowchart LR
    User["Author / CLI / Web PWA"] --> Shell["Desktop Shell (PySide6 LGPLv3) / CLI / Web Studio"]
    Shell --> Sync["MirrorLink & FileCompass"]
    Sync --> Editors["VellumMark / CodexPage / TeXAtelier / BookSpine"]
    Sync --> Narrative["ThreadLine / SeedOutline / PersonaIndex / CadenceMeter"]
    Sync --> Data["CellMatrix / KernelPad / StrataSQL / NodeStream / InferLab"]
    Data --> Viz["ChromaPlot (Card -> A0) / Schematica (9 SmartArt) / Tabularium / ScoreGlass"]
    Shell --> Research["BiblioDesk / PaperScope PDF Toolkit / Orthograph"]
    Shell --> AI["ScribeMind (65 Skills + Auto-Router + 16 GB Turbo-Eco)"]
    AI --> Backends["mistral.rs (127.0.0.1:1234) / Ollama (127.0.0.1:11434) / Zero-LLM"]
    Editors --> Dual["Dual-Engine Compiler (LaTeX PDF <-> ISO/IEC 29500 DOCX + OMML eqArr)"]
    Viz --> Dual
    Research --> Dual
    Dual --> Audit["OpenXML & PDF<->DOCX Parity Auditors"]
    Shell --> Safety["AnchorWAL WAL + KeystoneLock + SentinelScan + HealthBeacon"]
```

---

## 2. Pillar 1: Dual-Engine Compiler & Bidirectional OMML (`multiwriter/`)

The `multiwriter/` package is 100% MIT-licensed and has **zero GUI dependencies**, allowing headless server, CI, and CLI execution.

### 2.1 Parsing & Resolution Pipeline
1. **Project Ingestion (`multiwriter/parser/overleaf_project.py`):** Accepts a single `.tex` file, a multi-file project directory, or an Overleaf `.zip` archive. `safe_extract_zip` enforces canonical zip-slip, symlink, and byte-ceiling defenses before `find_main_tex`, `expand_tex_inputs`, and `parse_graphics_paths` resolve modular `\input`/`\include` trees and `\graphicspath` roots.
2. **Balanced-Brace LaTeX AST (`multiwriter/parser/latex_ast.py`):** Extracts `\geometry` layout settings, custom user macros (`extract_user_macros` / `expand_user_macros`), section hierarchy, `TableBlock` and `TikzBlock` structures, subfigures (`extract_subfigures`), callouts, hyperlinks/bookmarks (`sanitize_bookmark_name`), and inline runs.
3. **Bibliography & Vector Asset Preparation:**
   - `multiwriter/parser/bib_resolver.py` parses `.bib` databases with accent cleaning (`clean_latex_accents`), year disambiguation (`assign_year_disambiguation`), and short citation formatting.
   - `multiwriter/parser/tikz_renderer.py` detects and renders `tikzpicture` blocks.
   - `multiwriter/docx_engine/svg_vector.py` embeds dual-representation OOXML `asvg:svgBlip` SVG vectors paired with crisp high-DPI PNG fallbacks (`embed_svg_blip_in_docx_run`) and converts SVGs to PDF for LaTeX (`prepare_svg_assets_for_latex`).

### 2.2 Bidirectional Multiline `<m:eqArr>` OMML Equation Engine
Both `multiwriter/docx_engine/omml_converter.py` and `multi_writer/export/docx_export.py` provide symmetric, lossless bidirectional conversion between LaTeX math and native ISO/IEC 29500 Office Math Markup Language (OMML):

- **Forward (`LaTeX -> OMML`):**
  - `latex_inline_to_omml` converts inline `$...$` and `\(...\)` into native `<m:oMath>` runs.
  - `build_display_equation_omml_plan`, `latex_equation_to_omml_paras`, and `latex_subequations_to_omml_rows` handle single-line display equations (`$$...$$`, `\[...\]`, `equation`, `equation*`) and multiline aligned environments (`align`, `align*`, `aligned`, `gather`, `gather*`, `split`, `multline`, `flalign`, `subequations`), plus piecewise `cases` and matrices (`pmatrix`, `bmatrix`).
  - Depth-aware row (`\\`) and alignment (`&`) parsing emits native `<m:eqArr>` equation arrays with `<m:aln/>` alignment points inside `<m:oMathPara>` while preserving inner `cases`/matrix delimiters.
  - Numbered and `\tag{...}` equations are placed in clean borderless 1×2 OOXML layout tables (with `w:cantSplit` and zero floating frames), centering the equation and right-aligning equation numbers (`(1)`, `(2a)`, etc.).
- **Reverse (`OMML -> LaTeX`):**
  - `omml_to_latex` and `omml_eqarr_rows_to_latex` parse `<m:oMath>`, `<m:oMathPara>`, `<m:eqArr>`, `<m:aln/>`, fractions (`<m:f>`), radicals (`<m:rad>`), n-ary operators (`<m:nary>`), matrices (`<m:m>`), and scripts (`<m:sSup>`, `<m:sSub>`, `<m:sSubSup>`) back into clean LaTeX (`\begin{aligned} ... & ... \\ ... \end{aligned}`), passing full double round-trip verification (`LaTeX -> DOCX -> LaTeX -> DOCX`) in both the `python-docx` and pure-stdlib OOXML exporters.

### 2.3 Hardened Dual Compilation & Air-Gap TeX Cache
- `multiwriter/compiler.py` executes LaTeX engines (`pdflatex`/`xelatex`/`lualatex`/`latexmk`, `tectonic`, `docx-exact` via LibreOffice headless bridge, or `builtin` pure-Python PDF 1.4 renderer) strictly with `-norc`, `-no-shell-escape`, and `--` argument termination.
- `multiwriter/tex_cache_manager.py` (`TexCacheManager`) inspects installed TeX/Typst binaries and CTAN packages, verifies offline readiness (`verify_airgap_readiness`), and exports/imports SHA-256-verified `.tar.gz` CTAN cache packs.
- `multiwriter/auditor/openxml_compliance.py` and `pdf_docx_parity.py` certify zero floating frames (`<w:framePr>`), repeating `<w:tblHeader/>`, `<w:cantSplit/>`, heading `<w:keepNext/>`, body font consistency, OMML block counts, zero leaked LaTeX tokens, word/vocabulary recall, figure/table label matching, and numeric token parity.

---

## 3. Pillar 2: Desktop & Analytical Studio (`multi_writer/`)

### 3.1 LGPLv3 `PySide6`-First Compatibility Layer (`multi_writer/ui/qt_compat.py`)
- Multi-Writer binds to **PySide6 / Qt 6 (LGPLv3)** first and detects headless/offscreen runs (`QT_QPA_PLATFORM=offscreen`, `is_offscreen_webengine_blocked`, `can_use_webengine`) to avoid Chromium WebEngine crashes in CI or terminal environments.
- Official PyInstaller standalone distributions use **`--onedir`** mode with `--exclude-module PyQt6`, keeping Qt6/PySide6 shared libraries dynamically linked and end-user replaceable in full compliance with LGPLv3 §4(d)(1).
- `multi_writer/ui/main_window.py` (strictly modularized at 4,250 lines) delegates tab construction and document synchronization to `suite_tabs_mixin.py` and `document_sync_mixin.py`, with lazy PEP 562 module loading in `multi_writer/data_studio/__init__.py` to keep cold-start latency and RAM footprint minimal.

### 3.2 `MirrorLink` Synchronization & `AnchorWAL` WAL Persistence
- **4-Way Synchronization (`document_sync_mixin.py`):** Coordinates active manuscript state across `VellumMark` (Markdown), `CodexPage` (WYSIWYG `.docx`), `TeXAtelier` (`.tex`), and `BookSpine` (binder hierarchy) while enforcing project lockfiles (`.multiwriter.lock`) and external-edit conflict detection (`ExternalEditConflictError`).
- **Write-Ahead Transaction Journal (`multi_writer/core/recovery.py`):**
  - Every single-file save uses `atomic_write` / `atomic_write_bytes`: writes to a sibling temporary file, executes `os.fsync()`, atomically swaps via `os.replace()`, and `fsync`s the parent directory.
  - Multi-file saves execute inside `WalProjectTransaction`, recording pre-image backups and operation intents in `.mw_journal.wal.json`. If a process crashes or power fails mid-transaction, `recover_project_wal` deterministically rolls back all affected files to their exact pre-transaction bytes on next launch, and `sweep_orphaned_temp_files` cleans stray temp artifacts.
- **Offline Collaboration (`multi_writer/core/collab_merge.py`, `lan_sync.py`):**
  - `three_way_merge_markdown` performs base/ours/theirs line-level diff3 merging with explicit conflict markers.
  - `.mwreview` bundles (`export_review_bundle` / `verify_review_bundle` / `import_and_merge_review_bundle`) carry SHA-256 manifests and reject tampered payloads before merge.
  - `LanSyncServer` / `LanSyncClient` bind strictly to private RFC 1918 / loopback hosts (`validate_bind_host`), pair via 6-digit PIN (`generate_pairing_code`), and encrypt frames with AES-GCM.

### 3.3 `ScribeMind` Offline AI Engine (`multi_writer/ai/`)

```mermaid
flowchart TD
    Prompt["Author Prompt + Active Document + Project Root"] --> Router["Auto-Skill Router (route_relevant_skills, top_k=3)"]
    Router --> Skills["65 Built-In Skills (Suites A-K) + <project>/ai_skills/*.md"]
    Skills --> Precheck["Deterministic Pure-Python Pre-Checks (Always Runs, 0 LLM Required)"]
    Prompt --> Ctx["ProjectContextSnapshot (Binder, Bible, ThreadLine, BiblioDesk, Data, Assets)"]
    Precheck --> Selector["Backend Auto-Selector (select_auto_backend)"]
    Ctx --> Selector
    Selector --> B1["Priority 1: mistral.rs (127.0.0.1:1234, OpenAI-Compat Loopback)"]
    Selector --> B2["Priority 2: Ollama (127.0.0.1:11434, 16 GB Turbo-Eco q8_0 / keep_alive=3m)"]
    Selector --> B3["Priority 3: Zero-LLM Deterministic Editorial Engine (In-Process Python)"]
    B1 --> Guard["Numeric Grounding Auditor + SentinelScan Check"]
    B2 --> Guard
    B3 --> Guard
    Guard --> Interact["ManuscriptInteraction (Project-Root Jailed: CriticMarkup Tracked or Snapshot Undo)"]
```

Key architectural invariants of `ScribeMind`:
- **Strict Air-Gap & SSRF Loopback Lock:** `StrictAirGapPolicy` blocks all non-loopback network traffic (`AirGapBlockedError`). `OpenAICompatLoopbackClient` (`mistral.rs` on `http://127.0.0.1:1234`) and `OllamaClient` (`http://127.0.0.1:11434`) use `_NoRedirectHandler` / `build_strict_loopback_no_redirect_opener`, rejecting HTTP redirects and non-loopback endpoints. Managed Ollama processes inherit discard proxies (`HTTP_PROXY=http://127.0.0.1:9`, `HTTPS_PROXY=http://127.0.0.1:9`, `ALL_PROXY=http://127.0.0.1:9`), `DO_NOT_TRACK=1`, and `OLLAMA_NOHISTORY=1`.
- **16 GB RAM Turbo-Eco Tuning (`TurboEcoConfig`, `compute_turbo_eco_profile`):**
  - Enforces `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=3m`, analytical `temperature=0.2` (clamped `0.15..0.25`), and `num_thread=6` on 16 GB laptops.
  - Dynamically budgets context by task scope: `selection`/`paragraph` (`num_ctx=4096`, `num_predict=512`), `chapter`/`whole_thesis` (`num_ctx=8192`, `num_predict=768`), `multi_chapter` (`num_ctx=16384`, `num_predict=1024`).
  - RAM safety gates (`check_ram_budget_for_tier`, `check_model_ram_safety`, `recommend_safe_model_tier`) preserve `>= 4.0 GB` OS headroom and hard-block 32 GB workstation models (`mistral-nemo:12b`) below 24 GB physical RAM.
- **65 Auto-Routed Skills (`multi_writer/ai/skills.py`):** Ranks all 65 built-in skills across 11 suites (plus any custom `<project>/ai_skills/*.md` files) using prompt keywords, 85 canonical aliases, and 17 document-context detectors. Each skill combines a compact `<220`-token prompt with a deterministic pure-Python `precheck_fn` so zero-LLM execution still produces grounded diagnostics.
- **Project-Jailed `ManuscriptInteraction`:** All AI edits (`replace_range`, `rewrite_paragraph`, `insert_block`, `insert_comment`, `apply_tracked_change_criticmarkup`, `apply_direct_with_snapshot_undo`) resolve paths strictly inside `project_root` via `PathSecurity.safe_join`, defaulting to non-destructive CriticMarkup tracked changes (`{--old--}{++new++}`, `{>>comment<<}`) or snapshot-backed atomic undo (`undo_last`).

### 3.4 `ChromaPlot` Multi-Scale Physical Graphics Pipeline (`multi_writer/data_studio/vector_scale_presets.py`)
- Maps **7** physical output media (`business_card`, `journal_single_col`, `journal_double_col`, `a4_thesis`, `slide_16x9`, `iso_a1_poster`, `iso_a0_poster`) with exact millimeter dimensions, bleed margins (`0 mm` or `3 mm`), minimum body/title typography floors (`6.5 pt` → `24.0 pt` body; `8.5 pt` → `72.0 pt` title), minimum stroke widths (`0.5 pt` → `2.0 pt`), and effective raster DPI thresholds (`600/300` for handheld print; `300/150` for projected slides and posters).
- `scale_svg_for_medium` enforces physical `mm` root dimensions, `preserveAspectRatio="xMidYMid meet"`, `shape-rendering="geometricPrecision"`, XXE/DOCTYPE rejection, and idempotent 3 mm bleed frames + 8 corner crop marks (`data-role="print-guide"`).
- `audit_svg_optical_legibility` resolves CSS `<style>`, inline `style`, `<tspan>` inheritance, `viewBox -> mm -> pt` scale factors, and ancestor SVG `transform` matrices to catch microscopic text or hairline strokes before printing.
- `PublicationPlotterEngine`, `notebook_kernel.py` (`KernelPad`), and `quarto_slides.py` enforce Type-42 TrueType embedding (`pdf.fonttype=42`, `ps.fonttype=42`, `svg.fonttype="none"`), vector SVG preference, and 600-DPI PNG fallbacks (`0` legacy 150-DPI print defaults).

### 3.5 `PaperScope` Pure-Python PDF Toolkit (`multi_writer/references/pdf_toolkit.py`)
- Built 100% on Python stdlib (`MIT`, zero GPL/AGPL `pymupdf`/`fitz`/`poppler`/`pikepdf` imports), with optional BSD-3 `pypdf` cross-validation.
- Implements a full PDF object parser/serializer supporting classic `xref` tables, `/Prev` incremental update chains, PDF 1.5 `/Type /XRef` streams (PNG Up predictor 12) and `/Type /ObjStm`, inherited `/Pages` `/MediaBox`/`/CropBox`/`/Resources`/`/Rotate`, and raw `/FlateDecode` preservation.
- Security boundaries: refuses encrypted PDFs fail-closed (`PdfEncryptionError`), enforces a `100 MiB` (`104,857,600 B`) input ceiling (`PdfSizeLimitError`), validates `%PDF-` / byte-accurate `xref` / `%%EOF` framing on every output, and performs atomic `PathSecurity.safe_join` file writes.

### 3.6 `KeystoneLock`, `SentinelScan` & `HealthBeacon` Security Layers
- **`KeystoneLock` (`vault_privacy.py`):** `MWVAULT1` binary format with 42-byte authenticated header, **600,000-iteration PBKDF2-HMAC-SHA256**, **RFC 5869 HKDF-SHA256** domain subkey separation, AES-256-GCM AEAD (preferred) and stdlib SHA-256-CTR + HMAC-SHA256 fallback. See [CRYPTO_SECURITY_SPEC.md](CRYPTO_SECURITY_SPEC.md) for full mathematical specifications and NIST/RFC test vectors.
- **`SentinelScan` (`security.py`, `vault_privacy.py`, `plugin_sdk.py`):** AST-whitelisted formula evaluation (`safe_eval_arithmetic`, `safe_eval_row_expression` — zero `eval`/`exec`), `defusedxml` XXE hardening, `PrivacyPreflightScanner` (clinical IDs, SA IDs, PEM private keys, 8 secret regex families, 2,048-word BIP-39 mnemonic detection, personal paths), `scan_phishing_and_scam_links`, and SHA-256 plugin trust verification.
- **`HealthBeacon` (`doctor.py`):** Active rootless enforcement (`enforce_rootless_unprivileged`), 20 structured error codes (`MW-E001`–`MW-E020`), and zero-admin optional runtime installation guidance.

---

## 4. Pillar 3: Zero-CDN Offline Web Studio PWA (`web_studio/`)

`web_studio/src/` contains modular source files:
- `base_studio.html`, `wave_k_ui.html` — Core HTML5 shells and modals
- `wave_i_ux.css`, `wave_k_styles.css`, `wave_m2_explorer.css`, `wave_n_wizards_security.css` — Light/Dark/Sepia responsive themes and layout styles
- `wave_i_ux.js`, `wave_k_catalogs.js` (**506** symbols across **15** categories + **30** SIL OFL fonts incl. 4 Hebrew fonts + 38 code languages), `wave_k_features.js`, `wave_k_i18n.js`, `wave_l_links.js`, `wave_m2_explorer.js`, `wave_n_wizards_security.js` (Web Crypto `KeystoneLock`, `AnchorWAL`, `SentinelScan`, Install/Uninstall wizards)

`scripts/build_web_studio.py` deterministically assembles these modules into byte-identical `docs/index.html` and `index.html` (`1,829,400` bytes) and enforces four hard CI gates (`--check`):
1. Exact byte-for-byte parity between `docs/index.html`, `index.html`, and the modular build output.
2. Zero external CDN `<script src="https://...">` or `<link href="https://...">` tags.
3. Zero `eval(` or `new Function(` calls and balanced HTML5 `<script>` / `</script>` tags verified by `node --check`.
4. Byte-identical Service Worker (`sw.js` == `docs/sw.js`) for full offline PWA caching.

---

## 5. Experimental `nextgen/` Prototype Disclosure

> **Important Status Note (from `nextgen/STATUS.md`):** The `nextgen/` directory (`core-cpp/` C++20 IR library, `src-tauri/` Rust/Tauri v2 shell, `ui/` TypeScript/Vite frontend, and Android/Apple platform stubs) is an **early experimental architectural prototype** exploring a future compiled cross-platform desktop/mobile rewrite. It is **NOT** shipped in Multi-Writer v1.4.0 releases and is excluded from production CI packaging. All production desktop, CLI, and Web PWA capabilities live in `multiwriter/`, `multi_writer/`, and `web_studio/` → `docs/index.html`.

---

## 6. Commercial License & Verification Architecture

| Component | License | Packaging / Audit Enforcement |
|---|---|---|
| `multiwriter/`, `multi_writer/`, `web_studio/`, `nextgen/` | **MIT** | `LICENSE` |
| `PySide6`, `PySide6-Addons`, Qt 6 | **LGPLv3** | PyInstaller `--onedir` dynamic linking (`--exclude-module PyQt6`), `licenses/LGPL-3.0.txt` |
| `mistral.rs` / `Ollama` / `SmolLM2` / `Granite` / `Phi-4` / `Mistral` | **MIT / Apache-2.0** | Verified US/EU permissive open weights only |
| `python-docx`, `pypdf`, `lxml`, `Pillow`, `defusedxml`, `cryptography`, `pybtex`, `markdown`, `numpy`, `scipy`, `pandas`, `matplotlib`, `seaborn`, `duckdb`, `plotly` | **MIT / BSD / Apache-2.0 / PSF-2.0** | Enforced by `scripts/audit_zero_gpl_sbom.py --check` (**27** CycloneDX 1.5 SBOM components, **0** GPL/AGPL violations) |
| Test & Cross-OS Certification | **MIT** | **1,110 / 1,110 PASS** (`unittest`), `scripts/verify_macos.sh`, `scripts/verify_windows.ps1`, `.github/workflows/{ci,ci-cross-os,build-release}.yml` |
