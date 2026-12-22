# Multi-Writer v1.3.0 — Complete User Guide

> **Navigation:** [Documentation Index](../DOCUMENTATION_INDEX.md) · [Offline AI & Skills](OFFLINE_AI_AND_SKILLS.md) · [Architecture & API](ARCHITECTURE_AND_API.md) · [Security, CI & Licensing](SECURITY_CI_AND_LICENSING.md)

Multi-Writer is an **offline-first academic, scientific, and creative writing studio** uniting Scrivener-style long-form project organization, Plottr visual plotting, yWriter 7/8 interoperability, Aeon chronology, Obsidian knowledge graphs, Overleaf Pro LaTeX editing, Dual-Engine LaTeX PDF ↔ ISO/IEC 29500 Microsoft Word (`.docx`) compilation, multi-format publishing (EPUB 3, Fountain screenplays, Beamer/Reveal.js slides, Typst, Quarto), and an integrated R/Stata/Biostatistics Data Studio — all backed by **100% rootless installation** and an **air-gapped Apache-2.0 Offline AI engine**.

---

## 1. Installation, Web Studio PWA & Clean Uninstall

Every Multi-Writer desktop installer is **100% rootless** (zero Administrator / UAC / `sudo` privileges required). Choose either the **Lean Installer** (~120–180 MB) or the **All-in-One Offline-AI Bundle** (~1.25 GB with portable MIT Ollama + pure Apache-2.0 `smollm2:1.7b` pre-packed for air-gapped use).

### 1.1 Platform Installation Options

| Platform | Lean Distribution (Recommended for Minimal Footprint) | All-in-One Offline-AI Bundle (Zero-Internet Local LLM) | Default Install Location |
|---|---|---|---|
| **Windows (x64)** | `Multi-Writer-Setup.exe` (rootless Inno Setup wizard) or `Multi-Writer-Windows.zip` (portable `--onedir`) | `Multi-Writer-Windows-OfflineAI.zip` | `%LOCALAPPDATA%\Programs\Multi-Writer` |
| **macOS** | `Multi-Writer-macOS.zip` (extract `Multi-Writer.app` to `~/Applications`, or mount a local `.dmg` if packaged locally) | `Multi-Writer-macOS-OfflineAI.zip` (embeds `ollama_bundle` inside `Multi-Writer.app/Contents/MacOS/`) | `~/Applications/Multi-Writer.app` |
| **Linux (x64)** | `Multi-Writer-Linux.tar.gz` (`--onedir` archive) | `Multi-Writer-Linux-OfflineAI.tar.gz` | `~/.local/share/multi-writer` + `~/.local/bin/multi-writer` |
| **Web Studio (PWA)** | Live browser studio at **[yonatan-ariel-wolberg.github.io/Multi-Writer/](https://yonatan-ariel-wolberg.github.io/Multi-Writer/)** | Runs in any desktop/tablet/mobile browser (Chrome, Edge, Safari, Firefox) | Offline Service Worker (`docs/sw.js`) + `localStorage` auto-save |

#### Automated One-Line Installers (with Fail-Closed `SHA256SUMS.txt` Verification)
- **Windows (PowerShell):**
  ```powershell
  irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1 | iex
  ```
- **macOS & Linux (Bash, PEP 668 isolated `.venv` fallback):**
  ```bash
  curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash
  ```
- **Linux Desktop Icon Integration (Optional):**
  ```bash
  ./install_linux_desktop.sh
  ```
- **Web Studio PWA (Desktop, iPadOS, iOS, Android):** Open [yonatan-ariel-wolberg.github.io/Multi-Writer/](https://yonatan-ariel-wolberg.github.io/Multi-Writer/) and click **Install App** (desktop Chromium/Edge) or **Share → Add to Home Screen** (iOS/iPadOS/Android).

> **User Manuscripts Location:** Multi-Writer never writes manuscripts into protected OS directories (such as `Program Files`). By default, projects live safely in **`Documents/Multi-Writer Projects`** (verified with a real create-and-unlink write probe in `get_default_user_projects_dir()`).

### 1.2 Clean Uninstall (Preserving Your Manuscripts)

Multi-Writer uninstallers remove all application binaries, virtual environments, desktop/Start Menu shortcuts, Linux `.desktop` entries, macOS preferences/caches, Windows `HKCU` registry keys, and offline AI model caches (`ollama_models` / `ollama_bundle`) — **while preserving `Documents/Multi-Writer Projects` by default**.

- **Windows:**
  - Standard GUI: **Settings → Apps → Installed Apps → Multi-Writer → Uninstall** (or Start Menu → *Uninstall Multi-Writer*).
  - PowerShell one-liner:
    ```powershell
    irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.ps1 | iex
    # Opt-in: ALSO delete manuscripts in Documents\Multi-Writer Projects
    powershell -ExecutionPolicy Bypass -File uninstall.ps1 -PurgeUserData
    ```
- **macOS & Linux:**
  ```bash
  # Local command created by install.sh:
  ~/.local/bin/uninstall-multi-writer

  # Or remote one-liner:
  curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.sh | bash

  # Opt-in: ALSO remove manuscripts in ~/Documents/Multi-Writer Projects
  bash uninstall.sh --purge-user-data --yes

  # Remove Linux desktop launcher only:
  ./install_linux_desktop.sh --uninstall
  ```
- **Python Setup Wizard CLI:**
  ```bash
  python3 installer_gui.py --uninstall --yes
  ```

---

## 2. Workspace Layout, Themes & Keyboard Shortcuts

Multi-Writer uses a clean, distraction-minimized shell (`MultiWriterApp` in `multi_writer/ui/main_window.py`) organized into six zones:

1. **Left Activity Rail (56 px):** Instant switching across five primary workspaces — **Write** (`Ctrl+1`), **Plan** (`Ctrl+2`), **Cite** (`Ctrl+3`), **Data** (`Ctrl+4`), and **Diff** (`Ctrl+5`) — plus utility toggles for Binder visibility, Inspector visibility, Dark/Light Theme, and Focus Mode.
2. **Project Binder (Left Dock):** Scrivener-style hierarchical document tree with search filtering, drag-and-drop reparenting, Static & Smart Collections, Trash with restore, and split/merge tools.
3. **Central Workspace & Dual Split Editor:** Houses the active editor (Markdown, LaTeX Overleaf Pro, Word WYSIWYG, Scrivenings) or planning/analytics tab. Enable **View → Split Editor Side-by-Side** (`toggle_split_editor()`) to edit or inspect a secondary manuscript document, outline, or research note right beside your active chapter.
4. **Right Inspector & AI Assistant Dock:** Displays synopsis, notes, status/label, word targets, yWriter scene metadata, Snapshot history, Margin Comments, and the Air-Gapped Offline AI Assistant with Skill Picker.
5. **Status Bar:** Live word count, reading time, session goal progress, deadline daily pace (from `WritingLogTracker`), auto-save confirmation, and active Qt/AI health status.
6. **Dark & Light Themes:** High-contrast semantic design tokens (`DARK_TOKENS` / `LIGHT_TOKENS` in `multi_writer/ui/theme.py`) synchronized across every editor, table, graph, timeline, and Data Studio tab via `Ctrl+Shift+T`.

### Essential Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+O` / `Cmd+O` | Open existing Multi-Writer project |
| `Ctrl+S` / `Cmd+S` | Save project atomically + capture content-deduplicated Auto-Version snapshot |
| `Ctrl+Shift+E` | Open Multi-Format **Compile & Publish** dialog |
| `Ctrl+Shift+S` | Capture manual **Snapshot** with custom note |
| `Ctrl+1` … `Ctrl+5` | Switch Activity Rail workspace: `1` Write, `2` Plan, `3` Cite, `4` Data, `5` Diff |
| `Ctrl+B` | Toggle Left **Binder** panel |
| `Ctrl+Shift+I` | Toggle Right **Inspector** panel |
| `Ctrl+F` / `Ctrl+H` | In-document **Find** / **Find & Replace** |
| `Ctrl+Shift+F` | Project-wide **Search & Replace** (`ProjectSearchDialog`) |
| `Ctrl+Shift+C` | Insert **Citation** via `CitationPickerDialog` |
| `Ctrl+=` / `Ctrl+-` / `Ctrl+0` | Zoom editor font in / out / reset |
| `F11` | Toggle full-screen **Focus Mode** (auto-hides Binder & Inspector, restores on exit) |
| `Ctrl+Shift+Y` | Toggle **Typewriter Scrolling Mode** (centers active line in viewport) |
| `Ctrl+Shift+T` | Toggle **Dark / Light Theme** |
| `Ctrl+Z` / `Ctrl+Y` | Undo / Redo |
| `Ctrl+Q` / `Cmd+Q` | Quit cleanly (flushes dirty state and shuts down managed Ollama daemon) |

---

## 3. Writing & Structuring Suite

### 3.1 Scrivener-Grade Binder, Corkboard, Outliner, Scrivenings & Snapshots
- **Binder (`multi_writer/scrivener/binder.py`):** Organize Folders, Text Chapters/Scenes, Research Notes, Characters, Locations, Organizations, and Trash (`restore_from_trash()`, `empty_trash()`). Split a long document at the cursor (`split_selected_item()`) or merge multiple chapters (`merge_selected_items()`), and apply bulk status/label edits (`bulk_update_metadata()`).
- **Static & Smart Collections:** Group documents dynamically using `create_smart_collection()` (filter by status, label, keyword, POV, or search query) or curate manual sets with `create_static_collection()`.
- **Corkboard (`corkboard.py`):** Visual index cards displaying title, color-coded label strip, status stamp, and editable synopsis.
- **Outliner (`outliner.py`):** Tabular project overview showing word counts, targets, status, POV, tension, and progress bars.
- **Scrivenings (`scrivenings.py`):** Seamlessly view and edit all scenes inside a folder as a single continuous flowing manuscript while preserving per-scene boundaries on disk.
- **Automatic Rolling Autosave File Versioning & Snapshots:**
  - **Automatic Versioning:** Multi-Writer automatically captures rolling file versions **every 5 minutes** (`300000` ms timer) AND **on every `Ctrl+S` save** (configurable via **File → Auto-Version Snapshots (Every 5 min & Save)**).
  - **Content Deduplication & SHA-256 Verification:** Powered by `MultiWriterProject.take_snapshot()`, every snapshot hashes the document text with SHA-256 (`IntegrityAuditor.text_sha256`). Saving an unchanged document creates **zero duplicate versions**. When restoring (`restore_snapshot()`), Multi-Writer verifies the stored SHA-256 checksum before overwriting live text and automatically saves an `"Auto-snapshot before restore"` safety backup first.
  - **30-Version Rolling Retention:** `prune_snapshots(item_id, max_keep=30)` automatically keeps the most recent 30 snapshots per document so disk usage stays bounded while giving you full side-by-side comparison in the **Diff** workspace (`Ctrl+5`, `ManuscriptDiffViewer`).
  - Manual milestone snapshots remain available anytime via `Ctrl+Shift+S`.

### 3.2 Plottr Visual Timeline, Structural Templates & Series Bible
Implemented in `multi_writer/plottr/timeline.py` and `ui_tab.py` (persisted atomically to `plottr.json`):
- **Timeline Matrix:** Map color-coded **Plotlines** (rows) against **Story Beat Columns** (columns) with rich `SceneCard` items (act, description, characters, places, tags, completion flag). Filter cards across multiple facets (`filter_cards()`), export standalone SVG/HTML/Markdown outlines, and push scenes directly into your Binder (`sync_to_binder()`).
- **6 Built-In Structural Templates (`PLOTTR_TEMPLATES`):**
  1. **Three-Act Structure** (9 beats across Main Plot, Character Arc, Subplot)
  2. **Save the Cat (15 Beats)** (Blake Snyder's 15-beat screenplay/novel grid)
  3. **Hero's Journey (12 Stages)** (Campbell / Vogler monomyth)
  4. **Seven-Point Story Structure** (Dan Wells' 7 dramatic turns)
  5. **Dan Harmon Story Circle** (8-step circular character arc)
  6. **IMRaD / Doctoral Thesis Arc** (7 scientific beats: Problem Statement → Literature/RQs → Methodology → Benchmarks/Ablations → Empirical Results → Discussion/Limitations → Conclusion)
- **Series Bible (`SeriesBible`):** Share recurring Characters, Places, Tags, and multi-book timelines across sequels or companion papers, with JSON import/export.

### 3.3 yWriter 7/8 `.yw7` Round-Trip & Continuity Report
`YWriterIO` (`multi_writer/core/ywriter_io.py`) provides hardened XML import (`import_from_xml()`, using `defusedxml` or DTD/entity-blocking ElementTree) and full export (`export_to_xml()`, `export_to_file()`) for Simon Haynes' `.yw7` / `.yw8` project format:
- Preserves Parts, Chapters, Scenes, Goal / Conflict / Outcome fields, POV character, tension/relevance/humor/quality ratings, in-universe day/hour/minute chronometry, duration, unused-scene flags, Project Notes, Project Variables, and Character/Location/Item rosters.
- **Continuity Report (`generate_continuity_report()`):** Audits missing POV assignments, unused scenes, empty Goal/Conflict/Outcome fields, and character appearance distribution across chapters.

### 3.4 Manuskript Snowflake Wizard & Word-Frequency Heatmap
- **6-Step Snowflake Wizard (`multi_writer/core/snowflake_wizard.py`):** Guides authors from (1) One-Sentence Logline → (2) Three-Disaster Paragraph → (3) Character Dossiers → (4) One-Page Synopsis → (5) Character Arcs → (6) Scene Spreadsheet, with one-click idempotent Binder synchronization (`sync_to_project_binder()`) and full treatment generation (`generate_full_treatment()`).
- **Word & N-Gram Frequency Heatmap (`WordFrequencyAnalyzer` in `chronology.py`):** Tokenizes your manuscript (excluding stopwords) to surface overused words and 2/3-gram crutches per chapter as an offline HTML heatmap (`render_heatmap_html()`).

### 3.5 Aeon Chronology & Paradox Checker
`ChronologyEngine` (`multi_writer/core/chronology.py`, persisted to `chronology.json`) models real-world ISO dates, BCE negative years, and custom fantasy/sci-fi eras:
- Track `TimelineEvent` start dates, times, durations, thread lanes, locations, and participants alongside `CharacterBirthRecord` entries (automatic age calculation at every event via `compute_character_age()`).
- **Automated Paradox Checker (`detect_paradoxes()`):** Flags impossible character participation (events occurring before a character's birth or after death), overlapping physical presence in two different locations at the same timestamp, and chronological inversions where narrative scene order contradicts story dates without a flashback tag.

---

## 4. Academic & LaTeX Overleaf Pro Suite

### 4.1 Multi-File TeX Project Tree, Embedded PDF Viewer, SyncTeX & `.log` Inspector
Implemented in `multi_writer/editors/latex_editor.py`:
- **Multi-File Project Tree (`parse_tex_project_tree()`):** Recursively resolves `\input{}`, `\include{}`, `\subfile{}`, `\addbibresource{}`, and `\bibliography{}` into a collapsible left TeX explorer with cycle detection and `PathSecurity` symlink/traversal guards.
- **Embedded PDF Page Viewer & Preview Switcher:** Switch live between **KaTeX/Math Preview**, **Compiled PDF Pages** (rendered via `render_pdf_page_image()` using `pdftoppm`/`gs`), and **Raw `.log` Inspector** (`TeXLogInspector` parsing errors, warnings, undefined citations, and overfull `\hbox` notices).
- **Bidirectional SyncTeX (`parse_synctex_mapping()`):** Parses `.synctex.gz` / `.synctex` files to map source lines to PDF pages (`synctex_source_to_page()`) and PDF pages back to TeX source (`synctex_page_to_source()`).
- **Hardened Local Compilation (`OfflinePDFCompiler`):** Compiles with `-no-shell-escape`, `-synctex=1`, and `openin_any=p` inside `cwd=work_dir`. Supports smart autocomplete for `\begin{}` (auto-closing `\end{}`), `\includegraphics{}` scanning `assets/` and `figures/`, `\cite{}` keys, and `/` slash commands.

### 4.2 Dual-Engine LaTeX PDF ↔ ISO/IEC 29500 Word DOCX Parity Compiler (`multiwriter`)
Produce an Overleaf-identical LaTeX PDF and a native ISO/IEC 29500 Microsoft Word `.docx` from the **exact same Overleaf `.zip`, modular directory, or `.tex` source**, then certify zero drift:

```bash
# 1. Build native Word DOCX (with OMML equations, booktabs tables, auto-landscape wide tables)
multiwriter build main.tex -o thesis.docx --bib references.bib --title "Doctoral Thesis" --dpi 300

# 2. Dual-compile BOTH LaTeX PDF and Word DOCX + run OpenXML & Parity Certification
multiwriter dual thesis_overleaf.zip -o build_out --stem Thesis --pdf-engine auto --dpi 300

# 3. Audit ISO/IEC 29500 OpenXML compliance (0 floating frames, repeating headers, cantSplit, body font #38)
multiwriter audit build_out/Thesis.docx

# 4. Certify PDF <-> DOCX structural, numerical, figure/table, and vocabulary parity
multiwriter parity build_out/Thesis.pdf build_out/Thesis.docx
```

`--pdf-engine` accepts `auto` (tries `latexmk`/`pdflatex`/`xelatex`/`lualatex`, then `tectonic`, then `docx-exact` headless LibreOffice, and finally `builtin` pure-Python PDF-1.4 so bare PCs without TeX Live never dead-end), `latex`, `tectonic`, `docx-exact`, or `builtin`.

### 4.3 Word WYSIWYG Editor, Native Track Changes (`<w:ins>`/`<w:del>`), Comments & Footnotes
- **Word Editor (`DocxEditorTab` in `multi_writer/editors/docx_editor.py`):** Toggle seamlessly between WYSIWYG rich editing and raw Markdown, adjust page margins, headers/footers, alignment, and text colors.
- **Native ISO/IEC 29500 Track Changes & Comments (`DocxEngine` & `ReviewManager`):**
  - Export and import genuine Microsoft Word `<w:ins>` insertions, `<w:del>` / `<w:delText>` deletions, `word/comments.xml` threaded margin comments (`commentRangeStart`/`commentRangeEnd` with valid `ST_DecimalNumber` IDs), and `word/footnotes.xml` footnotes/endnotes (`[^1]: note`).
  - Manage project-wide margin comments and accept/reject tracked changes in `ReviewManager` (`review_comments.json`), or export them to LaTeX annotations (`\todo{}`, `\added{}`, `\deleted{}`).

### 4.4 JabRef / Zotero Citation Audit, PDF Highlight Extractor & Opt-In Identifier Lookup
Implemented in `multi_writer/references/manager.py` and `ui_tab.py`:
- **Local Library Import:** Import `.bib` (BibTeX/BibLaTeX), `.ris`, and read-only **Zotero / Mendeley SQLite** databases without locking live Zotero sessions.
- **Project-Wide Citation Audit (`audit_project_citations()`):** Scans all non-trash chapters for `[@key]`, `\cite`, `\parencite`, `\parencites`, `\textcite`, `\textcites`, `\autocite`, `\autocites`, `\citep`, and `\citet`, reporting cited keys, missing/undefined keys, uncited library references, and per-chapter citation counts.
- **PDF Highlight & Annotation Extractor (`extract_pdf_annotations()`):** Uses `pypdf` offline to extract `/Highlight`, `/Text`, `/Underline`, `/Squiggly`, `/StrikeOut`, and `/FreeText` annotations with 1-indexed page numbers and surrounding quote context, formatted as clean Markdown reading notes.
- **Opt-In DOI / PMID / arXiv / ISBN Lookup (`fetch_identifier_metadata()`):** Strictly air-gap-guarded (`allow_network=False` raises `PermissionError` by default). Only when you explicitly check the opt-in network lookup toggle does Multi-Writer query CrossRef (DOI), Europe PMC (PMID), arXiv, or Open Library (ISBN) — including automated retraction detection.

---

## 5. Obsidian Knowledge Graph & Review Tools

### 5.1 `[[Wikilinks]]`, Backlinks, Unlinked Mentions, Offline Graph View & Visual Canvas
Powered by `KnowledgeGraphEngine` (`multi_writer/core/knowledge_graph.py`):
- **Wikilink Syntax:** Link any chapter, research note, character, location, organization, or reference using `[[Target]]`, `[[Target|Alias]]`, or `[[Target#Heading|Alias]]`. Fenced code blocks and inline code spans are automatically ignored.
- **Backlinks & Unlinked Mentions:** Inspect every document pointing to the active item (`get_backlinks()`), and discover plain-text mentions of a title or alias that have not yet been wikilinked (`get_unlinked_mentions()`).
- **100% Offline Interactive Graph View:** Renders a Fruchterman–Reingold force-directed HTML5/SVG network (`render_graph_html(dark=True)`) with zero external CDNs.
- **Persistent Visual Canvas (`<project>/canvas.json`):** Arrange spatial `CanvasNode` cards and `CanvasEdge` connectors, auto-seed from the knowledge graph (`populate_canvas_from_graph()`), and export vector SVG or standalone HTML.

### 5.2 Hemingway / Vale 8-Category Readability & Style Linter
`ReadabilityStyleLinter` (`multi_writer/analysis/readability_linter.py`) computes Flesch Reading Ease, Flesch-Kincaid Grade Level, and Gunning Fog while highlighting exact character spans across **8 core categories** (plus custom `preferred_term` rules from `<project>/style_rules.json`):

| Category | Color | What It Flags |
|---|---|---|
| `very_hard_sentence` | Red (`#ef4444`) | Sentences exceeding 35 words |
| `hard_sentence` | Amber (`#f59e0b`) | Sentences between 25 and 35 words |
| `passive_voice` | Emerald (`#10b981`) | Auxiliary + past-participle passive constructions |
| `adverb` | Blue (`#3b82f6`) | `-ly` adverbs (excluding whitelisted adjectives/nouns like `family`, `early`) |
| `nominalisation` | Purple (`#a855f7`) | Heavy abstract nouns (`utilisation`, `implementation`, `perform an analysis`) |
| `cliche_or_filler` | Pink (`#ec4899`) | Wordy filler phrases and clichés (`due to the fact that`, `at this point in time`) |
| `spelling_mismatch` | Orange (`#f97316`) | Bidirectional `en-GB` ↔ `en-US` spelling lock violations |
| `undefined_acronym` | Cyan (`#06b6d4`) | Uppercase acronyms used before a `Full Term (ACR)` definition (supports project-wide check) |

### 5.3 Offline Spellchecker & `<project>/dictionary.txt`
`OfflineSpellChecker` (`multi_writer/editors/spellcheck.py`) combines a curated English + academic root lexicon, morphological inflection matching, optional OS dictionaries, and an atomic per-project `<project>/dictionary.txt` (`add_word()` / `remove_word()`). It automatically ignores LaTeX commands (`\cmd`), math (`$...$`), URLs, `[@cite]` keys, code blocks, numbers, and uppercase acronyms, delivering memoized Levenshtein edit-distance 1–2 suggestions without UI lag.

### 5.4 Notion `/` Slash Commands, Focus Dimming & Deadline Word-Goal Scheduler
- **9 Notion-Style `/` Slash Commands (`SLASH_COMMANDS` in `markdown_editor.py`):** Type `/` in either Markdown or LaTeX mode to expand context-aware snippets: `/table`, `/equation`, `/figure`, `/citation`, `/mermaid`, `/callout`, `/todo`, `/footnote`, and `/pagebreak`.
- **Focus Dimming (`set_focus_dimming()`):** Choose `"off"`, `"sentence"`, or `"paragraph"` dimming to highlight only your active unit of prose while softly fading surrounding text.
- **Deadline Word-Goal Scheduler (`WritingLogTracker` in `chronology.py`):** Logs daily word counts to `writing_log.json`, tracks writing streaks, calculates rolling average daily pace, and computes the exact daily words required to hit a target word count by your deadline (`calculate_deadline_plan()`, respecting your chosen writing days per week).

---

## 6. Multi-Format Publishing Suite

Open **File → Compile & Publish** (`Ctrl+Shift+E`, `CompileDialog`) to assemble selected Binder items in exact hierarchy order and publish to any target format:

| Target Format | Extension | Backing Engine | Key Highlights |
|---|---|---|---|
| **LaTeX Source & Overleaf Package** | `.tex` / `.zip` | `ManuscriptExporter` | Clean modular preamble, figures, and `.bib` bibliography bundle |
| **Native Word Document** | `.docx` | `DocxBuilder` / `DocxEngine` | ISO/IEC 29500 OpenXML, OMML math, repeating booktabs headers, Track Changes & comments |
| **Dual-Engine Certified Bundle** | `.pdf` + `.docx` + `.json` | `dual_compile_and_certify()` | Compiles both LaTeX PDF and native Word DOCX + runs OpenXML & parity audit report |
| **EPUB 3 Book** | `.epub` | `Epub3Exporter` | 4 ornamental chapter styles (`classic`, `modern`, `minimal`, `academic`), drop caps, 5 scene-break glyphs (`* * *`, `❦`, `— ◆ —`, `✦ ✦ ✦`, `§`), frontmatter/backmatter, optional PNG cover, plus **4-device live preview** (`paperback_6x9`, `kindle`, `tablet`, `phone`) |
| **Fountain Screenplay PDF** | `.pdf` / `.html` | `FountainParser` + `FountainExporter` | Full open-spec Fountain parser (title page, scene headings, action, characters, dialogue, parentheticals, dual dialogue, transitions, centered, lyrics) rendered to pure-Python **Courier 12 pt** Hollywood 1-page-per-minute PDF-1.4 |
| **LaTeX Beamer Slides** | `.tex` | `SlideDeckExporter.export_beamer()` | Splits on `##`, `\section`, or `---`; auto-detects `[fragile]` frames for code blocks; preserves `\note{}` speaker notes |
| **Offline Reveal.js HTML5 Slides** | `.html` | `SlideDeckExporter.export_reveal_html()` | 100% self-contained single-file HTML5 presentation with keyboard navigation, progress bar, presenter notes drawer, and dark/light toggle (zero CDNs) |
| **Typst Typesetting** | `.typ` (+ `.pdf`) | `TypstExporter` | Converts Markdown headings, figures, tables, `$math$`, and `@citekey` references to Typst `.typ`, invoking local `typst compile` when installed |
| **Markdown / Standalone HTML / ODT / RTF** | `.md` / `.html` / `.odt` / `.rtf` | `ManuscriptExporter` / `DocxEngine` | Clean universal manuscript interchange |

### Opt-In Quarto Executable Code Chunks (`{python}` / `{r}`)
> **Security Default = OFF (`allow_execute=False`):** Multi-Writer **never** executes embedded code chunks automatically when opening, previewing, or compiling a project.

To run fenced ```` ```{python} ```` or ```` ```{r} ```` Quarto / R Markdown chunks (`execute_code_chunks()` in `multi_writer/export/quarto_slides.py`), explicitly enable **"Execute Quarto {python}/{r} code chunks before compile"** in the Compile dialog (or pass `allow_execute=True` in Python). When opted in, chunks run in an isolated working directory using `sys.executable` or local `Rscript` under a strict per-chunk timeout (default `15` s), inserting stdout, native Markdown tables, and newly generated PNG/SVG figures inline directly below each chunk.

---

## 7. Data Studio & Biostatistics Pro

Switch to the **Data** workspace (`Ctrl+4`, `DataStudioWidget` in `multi_writer/data_studio/`) to analyze empirical datasets alongside your manuscript with zero copy-paste transcription errors.

### 7.1 Data Ingestion & Interactive Wrangling (`dataset.py`)
- **Supported Sources (`TabularDataLoader`):** CSV, TSV, Excel (`.xlsx`), **Read-Only SQLite (`load_sqlite_table()` using strict `mode=ro` URI + table-name whitelist)**, and optional Parquet (`load_parquet()`).
- **Spreadsheet Wrangling (`TabularDataset`):**
  - **Join:** `inner`, `left`, `right`, `full` relational merges (`join()`).
  - **Reshape:** `pivot()` (wide summaries with aggregation) and `melt()` (wide-to-long tidy conversion).
  - **Calculated Columns:** AST-validated `add_calculated_column()` backed by `safe_eval_arithmetic()` (**zero `eval()`/`exec()`**).
  - **Missing-Value Imputation:** `impute_missing()` supporting `mean`, `median`, `mode`, and `constant` strategies.
  - **Full History:** Multi-step `undo()` / `redo()` stack across edits and transformations.

### 7.2 R, Stata, Excel, Statistica & Biostatistics Engines (`stat_engine.py`, `math_prog.py`)
Every core statistical method runs in pure Python (with optional `scipy` acceleration when installed):
- **R-Style (`RLibrary`):** `lm()` OLS linear regression, `t_test()`, `anova_oneway()`, `cor_test()`.
- **Stata-Style (`StataEngine`):** `summarize()`, `summarize_detail()`, `regress_robust()` (HC heteroskedasticity-robust SEs).
- **Excel Formulas (`ExcelEngine`):** `VLOOKUP`, `INDEX_MATCH`, `COUNTIF`, `SUMIF`, `PMT`, `NPV`, `IRR`.
- **Statistica / Quality (`StatisticaEngine`):** `process_capability()` ($C_p$, $C_{pk}$), `xbar_r_chart()`, `shewhart_xbar_r()`, `pca()`.
- **Biostatistics Pro (`BiostatsEngine` & module functions):**
  - **Non-Parametric & Contingency:** `mann_whitney_u()`, `wilcoxon_signed_rank()`, `kruskal_wallis()`, `fisher_exact_2x2()`, `clopper_pearson_ci()` (exact binomial 95% CIs).
  - **Multiple-Testing Correction:** `adjust_pvalues()` supporting Benjamini–Hochberg FDR (`bh`), Bonferroni, and Holm–Bonferroni.
  - **Generalized Linear Models (IRLS):** `logistic_regression_irls()` (odds ratios & Wald CIs) and `poisson_regression_irls()` (rate ratios).
  - **Survival Analysis:** `kaplan_meier()` (step survival curves with censoring) and `log_rank_test()` (Mantel–Cox).
  - **Diagnostics, Resampling & ML Calibration:** `shapiro_wilk_approx()`, `levene_test()`, `compute_vif()`, `bootstrap_ci()`, and `roc_pr_calibration_metrics()` (AUROC, AUPRC, Brier score, ECE).
- **Linear Algebra & Optimization (`math_prog.py`):** `MatrixEngine` (Cholesky, QR, symmetric eigenvalues, determinant, linear systems), `SimplexLPSolver`, and `OptimizeEngine` (Newton/Bisection root finding, Nelder–Mead minimization, Simpson integration, RK4 ODE solver).

### 7.3 10 Publication SVG & 600-DPI PNG Charts (`plotter.py`)
`TableauPlotterEngine` renders publication-grade vector SVG (supporting physical `width_mm`/`height_mm` or `width_in`/`height_in` dimensions) and **600-DPI lossless PNG** (`export_png_600dpi()`), using colorblind-safe **Okabe–Ito** (`okabe_ito`) and **Viridis** (`viridis`) palettes alongside `tableau10`, `sunset`, `emerald`, and `slate`, with optional **error bars** and **significance brackets** (`*` / `**` / `***`):

- **Standard Charts:** Bar, Horizontal Bar, Line, Area, Scatter, Histogram, Box, Pie, Donut, Heatmap.
- **10 Publication Scientific Renderers:**
  1. **Violin Plot** (`violin`)
  2. **Box + Jitter Plot** (`box_jitter`)
  3. **Forest Plot** (`forest`)
  4. **Kaplan–Meier Survival Curve** (`kaplan_meier`)
  5. **Volcano Plot** (`volcano`)
  6. **ROC / Precision-Recall Curve** (`roc_pr`)
  7. **Bland–Altman Agreement Plot** (`bland_altman`)
  8. **Annotated Heatmap** (`annotated_heatmap`)
  9. **Faceted Small Multiples** (`faceted`)
  10. **Multi-Panel A/B/C/D Composite Figure** (`multi_panel` / `render_multi_panel_svg()`)

### 7.4 Multi-Sheet Calc Workbook, Reactive Dashboard, KNIME DAG Pipeline & Asset Shelf
- **Multi-Sheet Calc Workbook (`calc_workbook.py`):** Excel/Calc-compatible formula engine (`evaluate_formula()`, `evaluate_all()`), pivot tables (`create_pivot_table()`), conditional formatting, `goal_seek()`, and `.xlsx`/`.ods`/`.csv`/`.tsv` export.
- **Reactive KPI Dashboard (`dashboard_engine.py`):** Combine `KpiCard` widgets with interactive `ControlSlice` filters into a self-contained offline HTML dashboard (`render_html_dashboard()`).
- **KNIME-Style Visual DAG Pipeline (`knime_pipeline.py`):** Chain reproducible data-processing nodes (`CSVReaderNode`, `RowFilterNode`, `ColumnFilterNode`, `MathFormulaNode`, `NormalizerNode`, `GroupByAggregatorNode`, `JoinerNode`, `MissingValueHandlerNode`, `DuplicateRemoverNode`, `StringManipulatorNode`, `LinearRegressionNode`) inside a serialized `KnimePipeline`.
- **Figures & Tables Asset Shelf (`asset_shelf.py`):** Pin any generated SVG/600-DPI PNG plot or booktabs LaTeX/Markdown table (`TableExporter`) to the **Asset Shelf** with persistent `fig:`/`tab:` labels and captions for one-click insertion into your manuscript — and automatic cross-checking by the `data_figures_citations` Offline AI skill.
- **Atomic Project Persistence:** Data Studio state saves atomically via `atomic_write()` to `<project>/data_studio/workspace.json` and `<project>/figures/assets_shelf.json`, restoring your active tables, charts, workbooks, and pinned assets cleanly on project reopen.
