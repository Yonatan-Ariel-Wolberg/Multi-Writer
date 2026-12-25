# Multi-Writer User Guide

**Version:** `1.4.0`
**Audience:** Doctoral researchers, academics, technical writers, clinicians, policy analysts, data scientists, and fiction authors.
**Related Documents:** [README.md](../README.md) · [MODULES_REFERENCE.md](MODULES_REFERENCE.md) · [CLI_AND_API_REFERENCE.md](CLI_AND_API_REFERENCE.md) · [SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md](SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md)

---

## 1. Rootless Installation & Clean Uninstall

Multi-Writer installs entirely in **unprivileged user-space** — no administrator elevation, no system-wide library overwrites, and no telemetry.

### 1.1 Choosing Your Distribution
- **Web Studio PWA (Zero Install):** Open `https://yonatan-ariel-wolberg.github.io/Multi-Writer/` or local `docs/index.html` in any modern browser. Use *Add to Home Screen* on tablets/mobile or *Install App* on desktop for offline Service Worker caching.
- **Lean Desktop Installer:** Includes the full 32-module Desktop Studio (`PySide6` LGPLv3 `--onedir`), all 65 `ScribeMind` deterministic zero-LLM pre-checks, 50 `BlueprintShelf` templates, `PaperScope` PDF Toolkit, `ChromaPlot`, and `Schematica`.
- **All-in-One Offline-AI Bundle:** Adds portable CPU-Eco `Ollama` (MIT) and pre-packed Apache-2.0 `smollm2:1.7b` weights so LLM inference works completely air-gapped on first launch.
- **Python Editable / CLI Install:** Ideal for HPC, CI, or scripting workflows (`pip install -e .` for CLI-only; `pip install -e ".[gui]"` or `".[full]"` for desktop + analytics).

### 1.2 Running the Guided Install Wizards
- **macOS & Linux:**
  ```bash
  # Interactive rootless installer (verifies SHA256SUMS.txt fail-closed)
  curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash

  # Dry-run preview before modifying disk
  bash install.sh --dry-run

  # Isolated source install into a custom user directory
  bash install.sh --source --prefix "$HOME/.local/opt/multi-writer"
  ```
- **Windows (PowerShell — zero UAC prompt):**
  ```powershell
  irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1 | iex
  # Optional preview:
  .\install.ps1 -DryRun
  ```
- **Graphical / CLI Setup Wizard (`installer_gui.py`):**
  ```bash
  python3 installer_gui.py          # Graphical wizard (PySide6 or tkinter)
  python3 installer_gui.py --cli    # Terminal interactive wizard
  ```

### 1.3 Clean Manuscript-Safe Uninstall
By default, **all uninstallers keep your manuscripts in `Documents/Multi-Writer Projects` untouched**:
```bash
# macOS / Linux
bash uninstall.sh --dry-run       # Preview removals
bash uninstall.sh --yes           # Remove binaries, shortcuts & caches (keeps manuscripts)
bash uninstall.sh --keep-config   # Also retain user preferences

# Graphical or CLI 4-Step Graceful Uninstall Wizard
python3 uninstaller_gui.py
python3 uninstaller_gui.py --cli --dry-run --json
```
```powershell
# Windows PowerShell
powershell -ExecutionPolicy Bypass -File uninstall.ps1 -DryRun
powershell -ExecutionPolicy Bypass -File uninstall.ps1 -Yes
```
Pass `--purge-user-data` (macOS/Linux) or `-PurgeUserData` (Windows) **only** if you explicitly want to delete `Documents/Multi-Writer Projects`.

---

## 2. Workspace Layout, Focus Presets & Navigation

### 2.1 Calm Academic Focus Mode, `+ Tools` Drawer & Workspace Presets
Multi-Writer opens cleanly into **Academic Focus Mode** by default — exposing just **4 calm core tabs** while tucking all specialist modules one click away in **`+ Tools ▾`** and **`Ctrl+K`** (`multi_writer/ui/focus_presets.py`):
1. **`academic_focus` (Academic Focus — Default, 4 Tabs):** Shows only `VellumMark` (Markdown), `TeXAtelier` (LaTeX), `CellMatrix & ChromaPlot` (Data & Figures), and `BiblioDesk` (References).
2. **`zen_writer` (Zen Writer — 1 Tab):** Distraction-free single-tab editor (`VellumMark`) with binder and inspector tucked away.
3. **`academic_latex` (Academic & TeXAtelier):** Adds `CodexPage` (Word) and `DeltaTrace` (Visual Diff) alongside the 4 core tabs.
4. **`novel_scrivener` (Fiction & BookSpine):** Focuses on `VellumMark`, `BookSpine` (Scrivenings, Corkboard, Outliner), `ThreadLine`, and `PersonaIndex`.
5. **`data_sql_notebooks` (Data, StrataSQL & KernelPad):** Focuses on `CellMatrix`, `KernelPad`, `StrataSQL`, `NodeStream`, `InferLab`, `ChromaPlot`, and `ScoreGlass`.
6. **`office_suite` (CodexPage & PodiumStage):** Focuses on `CodexPage`, `CellMatrix`, `PodiumStage`, `BlueprintShelf`, and `PaperScope`.
7. **`full_studio` (Full Suite — All 14 Tabs):** Exposes all 32 unique Multi-Writer modules simultaneously.

- **Opt-In `+ Tools ▾` Drawer:** Click **`+ Tools ▾`** in Desktop or Web Studio to reveal and jump to any specialist module without flooding your tab bar.
- **Uncluttered CLI Help:** `multiwriter --help` shows the **6 core daily commands** (`thesis`, `dual`, `table`, `chart`, `audit`, `doctor`); run `multiwriter --help-all` for all 34 subcommands across all 32 unique modules.

### 2.2 Themes, Locales & Accessibility
- **3 Themes:** `light`, `dark`, and `sepia` (warm low-glare paper palette) with compact viewport ergonomics (`theme.py`).
- **6 Built-In UI Locales:** English (`en`), Spanish (`es`), French (`fr`), German (`de`), Arabic (`ar`), and Hebrew (`he`), with automatic right-to-left (RTL) layout mirroring (`i18n.py` supports 9 RTL locale codes).
- **56 Keyboard Shortcuts:** Press the Command Palette or open the Shortcut Cheatsheet (`shortcut_cheatsheet.py`) to filter all **56** shortcuts across **7** categories (*File & Project*, *Navigation & Focus*, *Writing & Formatting*, *Code, Math & Symbols*, *Data, SQL & Notebooks*, *Collaboration, Git & Review*, and *Export, Print & Security*).
- **`FileCompass`:** Browse nested project folders safely inside your project root; clicking any of **26** supported extensions routes directly to the matching module (`VellumMark`, `CodexPage`, `TeXAtelier`, `CellMatrix`, `KernelPad`, `StrataSQL`, `BiblioDesk`, `PaperScope`, etc.).

---

## 3. Core Writing & Publishing Workflows

### 3.1 `VellumMark` (Markdown & CriticMarkup)
- Type `/` anywhere to trigger slash commands (`expand_slash_command`) for headings, tables, figures, equations, code blocks (40 languages), and callouts.
- Use **Typewriter Sprint Mode** (`typewriter_mode.py`) to keep the active line vertically centered and track word-count sprints.
- Track editorial changes inline using CriticMarkup (`{--deleted--}`, `{++inserted++}`, `{~~old~>new~~}`, `{>>comment<<}`) and accept/reject cleanly.

### 3.2 `CodexPage` (Rich Layout & `.docx`/`.odt`/Legacy `.doc` Editing)
- Edit paginated pages with configurable ISO/US paper sizes, margins, section breaks, and Roman (`i, ii, iii`) to Arabic (`1, 2, 3`) page renumbering (`paginated_word_canvas.py`).
- Open legacy binary `.doc` and `.dot` Word files completely offline via Multi-Writer's pure-Python OLE2 Compound File reader (`ole2_reader.py` — zero external office binaries required).
- Review, accept, or reject tracked changes (`w:ins` / `w:del`) and comments (`extract_docx_comments`) directly inside `.docx` files.

### 3.3 `TeXAtelier` & Dual-Engine Compilation (`.tex` PDF ↔ Native `.docx`)
1. Import a single `.tex` file, a modular thesis directory, or an Overleaf `.zip` archive into `TeXAtelier`.
2. Run real-time `LaTeXDiagnosticsEngine` checks (undefined labels, broken citations, unbalanced environments) and navigate between `.tex` source and rendered PDF via SyncTeX.
3. **Bidirectional Multiline Equations (`<m:eqArr>`):** Write inline math (`$...$`, `\(...\)`), display math (`$$...$$`, `\[...\]`, `equation`), multiline equations (`align`, `align*`, `aligned`, `gather`, `split`, `multline`, `flalign`, `subequations`), `cases`, and matrices (`pmatrix`, `bmatrix`). When compiling to `.docx`, Multi-Writer emits native editable Word OMML (`<m:oMath>`, `<m:oMathPara>`, `<m:eqArr>`, `<m:aln/>`) with borderless right-aligned numbering tables—and imports Word OMML equations cleanly back to LaTeX without flattening multiline rows.
4. Click **Dual Compile & Certify** (or run `multiwriter dual`) to produce both a compiled PDF (`pdflatex`/`tectonic`/`docx-exact`/`builtin`) and an ISO/IEC 29500 `.docx` plus a JSON parity certification report checking word recall, figure/table counts, OMML blocks, numeric token parity, and zero leaked LaTeX commands.

### 3.4 `BookSpine`, `PodiumStage`, `Bookwright`, `CueSheet` & `BlueprintShelf`
- **`BookSpine`:** Organize chapters and scenes in a hierarchical Binder tree, rearrange index cards on the Corkboard, edit synopsis/status/POV columns in the Outliner, read contiguous chapters in Scrivenings mode, and import/export `.scriv` bundles.
- **`PodiumStage`:** Author presentation decks with speaker notes, pacing/duration estimates, slide reveals, embedded `ChromaPlot` SVG charts, and export to `.pptx`, Beamer `.tex`, or HTML slides.
- **`Bookwright`:** Export reflowable EPUB 3 books with live e-reader preview, convert PDFs to archival PDF/A-2b via Ghostscript preflight (`pdfa_preflight.py`), compute paperback spine width and full-wrap cover specs, or export via the zero-TeX native PDF 1.4 writer (`native_pdf_fallback.py`).
- **`CueSheet`:** Draft screenplays and stageplays in `.fountain` syntax with live beat breakdowns and formatted screenplay export.
- **`BlueprintShelf`:** Launch the Template Gallery to pick from **50** built-in templates across **5** categories (18 Journals & Academic, 7 Technical Writing & Manuals, 9 Fiction & Screenwriting, 7 Non-Fiction & Books, 9 Professional & Correspondence), plus **7** table templates and **7** figure templates. Use **Mail Merge** (`MailMergeDialog` / `render_mail_merge`) to batch-fill `{{placeholder}}` templates from `.csv` or `.json` records.

### 3.5 Cross-Editor Symbol, Hebrew, Niqqud, Rashi & Font Picker
Open the **Symbol Picker** from `VellumMark`, `CodexPage`, `TeXAtelier`, or Web Studio to insert:
- **536** symbols in Desktop Python (**506** in Web Studio) across **15** searchable categories, including:
  - **Hebrew Letters & Punctuation** (32 entries: Alef–Tav, final forms, Geresh, Gershayim, Maqaf, Sof Pasuq)
  - **Hebrew Vowelisation (Niqqud & Vocalised)** (64 entries: combining Niqqud points + pre-vocalised letter forms)
  - **Hebrew Rashi Script (27 Letters)** (27 semi-cursive Rashi commentary forms rendered with `Noto Rashi Hebrew` CSS/OOXML styling)
- **31** SIL OFL 1.1 open-source fonts (30 in Web Studio), including **4 dedicated SIL OFL Hebrew fonts**:
  1. **`Noto Rashi Hebrew`** (Rashi / Guttman Rashi commentary script)
  2. **`Noto Serif Hebrew`** (David / FrankRuehl classical serif equivalent)
  3. **`Frank Ruhl Libre`** (editorial Hebrew serif)
  4. **`Ezra SIL`** (SBL Hebrew biblical/scholarly vowelised script)
- Selecting a symbol inserts the exact format required by the active editor (Unicode glyph for `VellumMark`, OOXML run / Rashi XML span for `CodexPage`, or LaTeX command for `TeXAtelier`).

---

## 4. Long-Form Narrative & Fiction Workflows

- **`ThreadLine`:** Map chapters across multiple plotlines (Main Plot, Character Arcs, Subplots) using 6 structural templates (Three-Act, Save the Cat 15-Beat, Hero's Journey 12-Stage, Seven-Point, Story Circle, or IMRaD/Doctoral Thesis Arc). Track calendar dates and character ages with the Chronology timeline (`chronology.py`).
- **`SeedOutline`:** Step through the 10-stage Snowflake narrative wizard (`snowflake_wizard.py`) from a one-sentence summary to full character sheets and scene spreadsheets, syncing directly into `BookSpine`.
- **`PersonaIndex`:** Maintain your Character, Location, and World Bible (`entity_bible.py`), auto-scan manuscript occurrences, audit dialogue speaker balance (`DialogueTracker`), and import/export `.yw7` scene projects (`ywriter_io.py`).
- **`CadenceMeter`:** Monitor word frequency, chapter pacing curves, readability grade trajectories, daily writing streaks, and deadline targets (`story_analytics.py`, `chronology.py`).

---

## 5. Data, Computation & Publication Visuals

### 5.1 `CellMatrix`, `KernelPad`, `StrataSQL`, `NodeStream` & `InferLab`
- **`CellMatrix`:** Edit multi-sheet spreadsheets (`.xlsx`, `.csv`, `.tsv`) with formulas (`SUM`, `AVERAGE`, lookup, spill arrays) evaluated through a strict AST sandbox—zero `eval()`/`exec()`—and export formatted `.xlsx` workbooks.
- **`KernelPad`:** Run persistent local Python and R code cells (`.ipynb` compatible), inspect variables, set step-debugger breakpoints, wire interactive `mw_slider`/`mw_dropdown`/`mw_checkbox` widgets, and capture Matplotlib plots automatically as **Type-42 vector SVG + 600-DPI PNG**.
- **`StrataSQL`:** Inspect SQLite databases (`.sqlite`, `.db`) strictly in read-only mode (`?mode=ro`) and attach Parquet tables via optional DuckDB.
- **`NodeStream`:** Chain visual ETL pipeline nodes (`CSVReaderNode`, `RowFilterNode`, `ColumnFilterNode`, `MathFormulaNode`, `NormalizerNode`, `GroupByAggregatorNode`) for reproducible table transformations.
- **`InferLab`:** Run Mann–Whitney U, Wilcoxon signed-rank, Kruskal–Wallis, Fisher exact 2×2, exact Clopper–Pearson 95% CIs, Benjamini–Hochberg/Bonferroni p-value adjustments, IRLS logistic/Poisson regression, matrix decompositions, and Simplex linear programming.

### 5.2 `ChromaPlot` — Multi-Scale Print Presets (Business Card → ISO A0 Poster)
Compose single-panel or multi-panel publication figures (`publication_plotter.py`) with Okabe–Ito / Viridis accessible palettes, short LOF/LOT captions, and one-click physical medium presets (`vector_scale_presets.py`):

| Preset ID | Physical Medium | Trim Size (mm) | Bleed | Min Body / Title Font | Min Stroke | Target / Min DPI |
|---|---|---:|---:|---:|---:|---:|
| `business_card` | Business Card (ISO/IEC 7810) | `85 × 55` | `3 mm` | `6.5 / 8.5 pt` | `0.50 pt` | `600 / 300` |
| `journal_single_col` | Journal Single Column | `89 × 68` | `0 mm` | `7.0 / 9.0 pt` | `0.50 pt` | `600 / 300` |
| `journal_double_col` | Journal Double Column | `183 × 120` | `0 mm` | `7.5 / 10.0 pt` | `0.60 pt` | `600 / 300` |
| `a4_thesis` | A4 Thesis Plate (`210 × 297`) | `160 × 110` | `0 mm` | `8.0 / 11.0 pt` | `0.75 pt` | `600 / 300` |
| `slide_16x9` | 16:9 Presentation Slide | `338.67 × 190.5` | `0 mm` | `14.0 / 24.0 pt` | `1.25 pt` | `300 / 150` |
| `iso_a1_poster` | ISO A1 Conference Poster | `594 × 841` | `3 mm` | `20.0 / 56.0 pt` | `1.50 pt` | `300 / 150` |
| `iso_a0_poster` | ISO A0 Conference Poster | `841 × 1,189` | `3 mm` | `24.0 / 72.0 pt` | `2.00 pt` | `300 / 150` |

Before exporting to print or journal portals, run `audit_svg_optical_legibility` (catches unreadable downscaled text or hairline strokes) and `check_effective_raster_dpi` (validates embedded PNG/JPEG/GIF/BMP pixel resolution at physical print size).

### 5.3 `Schematica` (9 Native SmartArt Layouts), `Tabularium` & `ScoreGlass`
- **`Schematica`:** Convert indented Markdown outlines directly into crisp geometric SVGs across **9** native SmartArt layouts (`chevron_process`, `circular_cycle`, `pyramid`, `inverted_funnel`, `venn_diagram`, `matrix_2x2`, `radial_hub`, `concentric_target`, `pillar_cards`) and **4** palettes (`okabe_ito`, `viridis`, `academic_navy`, `monochrome`), or build flowcharts/DAGs/sequences/ER/Gantt/mindmaps/timelines via `SmartDiagramEngine` (7 families) and offline `MermaidRenderer`.
- **`Tabularium`:** Build complex merged-cell academic tables visually (`ComplexTableBuilderDialog`) and emit matching `booktabs`/`tabularx`/`longtable`/`sidewaystable` LaTeX and repeating-header ISO/IEC 29500 `.docx` tables.
- **`ScoreGlass`:** Assemble offline KPI cards and reactive filter slices over local datasets (`dashboard_engine.py`).

---

## 6. Research, Language & `ScribeMind` Offline AI Workflows

### 6.1 `BiblioDesk` & `PaperScope` PDF Toolkit
- **`BiblioDesk`:** Import `.bib`, `.ris`, or read-only local reference SQLite databases, automatically repair Mendeley BibTeX export quirks (`clean_mendeley_bibtex`), format references offline in 6 CSL styles (`apa`, `nature`, `vancouver`, `ieee`, `chicago`, `harvard`), and run `audit_project_citations` to flag missing or unused citekeys.
- **`PaperScope`:** Open and annotate local PDFs offline, or run any pure-Python **PDF Toolkit** operation (`pdf_toolkit.py`):
  - **Merge** multiple PDFs cleanly with sequential object renumbering.
  - **Split / Chunk** by flexible page specs (e.g., `"1,3-5,last"` or fixed N-page chunks).
  - **Reorder, Delete & Rotate** pages (`0°`, `90°`, `180°`, `270°` absolute or relative).
  - **Annotate & Sync** (`/Text` sticky notes and `/Highlight` quads exported to JSON, Markdown, or directly into `BiblioDesk` highlights).
  - **Stamp** semi-transparent diagonal watermarks, running headers/footers, and `"Page X of Y"` labels.
  - **Metadata Edit & Privacy Scrub** (strips `/Info`, XMP `/Metadata`, `/PieceInfo`, and personal authoring metadata before double-blind peer review).

### 6.2 `Orthograph`
Run offline spell-checking with custom project dictionaries (`spellcheck.py`), offline grammar checks (`grammar_engine.py`), 8-category readability & AI-cliché linting (`readability_linter.py`), and cross-chapter acronym/terminology parity audits (`terminology_auditor.py`).

### 6.3 `ScribeMind` — 65 Auto-Routed Skills, 16 GB Turbo-Eco & Project-Jailed Edits
1. **Automatic Skill Selection:** Type any natural-language request in the `ScribeMind` Assistant Pane. The **Auto-Skill Router** (`route_relevant_skills`) inspects your prompt and active document context to automatically activate the top relevant skills from all **65** built-in skills across **Suites A–K** (App Mastery, Architecture, Prose & Humanization, Math/Stats Integrity, Data/Visual Copilots, Literature/Citations, LaTeX/OOXML QA, Peer Review/Viva, Privacy/Governance, Fiction/Screenplay Craft, and Domain-Specialist Coaches)—or pin any specific skill manually.
2. **Custom Per-Project Skills:** Create Markdown files in `<project>/ai_skills/*.md` with frontmatter (`name`, `description`, `scope`, `temperature`, `modules`) to add domain-specific checklists that travel with your project.
3. **16 GB RAM Turbo-Eco & 3-Backend Auto-Selection:**
   - Priority 1: **`mistral.rs`** (`http://127.0.0.1:1234`, MIT/Apache-2.0 Rust OpenAI-compatible server).
   - Priority 2: **Managed `Ollama`** (`http://127.0.0.1:11434`, MIT, **16 GB Turbo-Eco**: `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_KEEP_ALIVE=3m`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_NUM_PARALLEL=1`, analytical `temperature=0.2`).
   - Priority 3: **Built-in Zero-LLM Deterministic Engine** (0 extra RAM, runs instantly on every machine with all 65 skill pre-checks, numeric grounding checks, and `SentinelScan` preflight).
4. **Safe Project-Jailed Manuscript Edits:** Ask `ScribeMind` to rewrite a paragraph, insert a structured block, or add margin notes. By default, `ManuscriptInteraction` writes **non-destructive CriticMarkup tracked edits** (never touching files outside your project root) or records an atomic undo snapshot so you can revert any change in one click.

---

## 7. Security, Collaboration & Recovery Workflows

- **Locking Sensitive Projects (`KeystoneLock`):** Set a project passphrase via `KeystoneLock` to create a 600,000-iteration PBKDF2 + HKDF-SHA256 password gate (`.mw_access.gate.json`) or export an authenticated AES-256-GCM `.mwvault` archive.
- **Pre-Export Privacy Screening (`SentinelScan`):** Run `PrivacyPreflightScanner` and `scan_phishing_and_scam_links` before sharing manuscripts or datasets to detect personal filesystem paths, clinical/patient IDs, SA ID numbers, PEM private keys, API secrets, BIP-39 seed phrases, or homograph links.
- **Crash Recovery (`AnchorWAL`):** If your laptop loses power during a multi-file compile or refactor, `AnchorWAL` automatically detects `.mw_journal.wal.json` on restart and restores your files cleanly without corruption.
- **Collaborating Offline (`MirrorLink` & `DeltaTrace`):** Export a SHA-256-verified `.mwreview` bundle for supervisors or co-authors, merge returned edits via 3-way diff3 (`three_way_merge_markdown`), sync over a private LAN with a 6-digit PIN (`LanSyncServer`), or commit snapshots through the hardened local Git panel (`LocalGitService`).
- **Diagnostics (`HealthBeacon`):** Run `python3 -m multi_writer.core.doctor --guide` at any time to verify environment health, inspect any `MW-E001`–`MW-E020` code, and get exact zero-admin install commands for optional tools (`pdflatex`, `biber`, `python3`, `Rscript`, `ollama`).
