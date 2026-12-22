# Multi-Writer v1.3.0 — System Architecture & Programmatic API Reference

> **Navigation:** [Documentation Index](../DOCUMENTATION_INDEX.md) · [User Guide](USER_GUIDE.md) · [Offline AI & Skills](OFFLINE_AI_AND_SKILLS.md) · [Security, CI & Licensing](SECURITY_CI_AND_LICENSING.md)

This document details Multi-Writer v1.3.0's internal system architecture, complete module inventory, LGPLv3 `PySide6`-first UI compatibility layer, crash-safe atomic persistence and security primitives, verified computational performance invariants, and copy-pasteable Python API & CLI examples.

---

## 1. High-Level System Architecture

Multi-Writer is structured into two cleanly separated Python packages — the MIT dual-engine academic compiler (`multiwriter/`) and the desktop writing/analytics/AI studio (`multi_writer/`) — complemented by rootless packaging scripts (`scripts/`, `installer/`), the zero-install Web Studio PWA (`docs/`), and the permissive next-generation Tauri v2 + C++20/Rust core (`nextgen/`).

```mermaid
flowchart TD
    UI["Desktop Shell MultiWriterApp (PySide6 LGPLv3 -> PyQt6 -> Headless via qt_compat.py)"]
    CLI["CLI Dual-Engine Entrypoint (multiwriter build | dual | audit | parity)"]
    PWA["Web Studio PWA (docs/index.html + docs/sw.js)"]

    subgraph Core["Project Core and Atomic Persistence (multi_writer/core/)"]
        PROJ["MultiWriterProject (Binder, SHA-256 Snapshots, 30-ver Retention)"]
        REC["Atomic I/O and Recovery (atomic_write + fsync + CrashRecoveryJournal)"]
        SEC["Security Suite (PathSecurity, HTMLSanitizer, AES-256-GCM Vault)"]
        KG["KnowledgeGraphEngine and Canvas (Wikilinks, Backlinks, canvas.json)"]
        CHR["Chronology, WritingLog and WordFreq (chronology.json, writing_log.json)"]
        REV["ReviewManager (review_comments.json, Track Changes)"]
    end

    subgraph Editors["Editors and Linting (multi_writer/editors/ and analysis/)"]
        MD["OverleafMarkdownEditor (9 Slash Commands, Focus Dimming)"]
        TEX["LaTeX Overleaf Pro (TeX Tree, SyncTeX, PDF Pages, .log)"]
        DOCXED["DocxEditorTab (WYSIWYG, Track Changes, Footnotes)"]
        LINT["ReadabilityStyleLinter and OfflineSpellChecker (8 Categories + Memoized Levenshtein)"]
    end

    subgraph DataAI["Data Studio and Air-Gapped AI"]
        DS["Data Studio PEP 562 Lazy (TabularDataset, Biostats, 10 SVG/600-DPI Plots, Calc, KNIME)"]
        AI["OfflineAIEngine and SkillRegistry (127.0.0.1 Ollama, smollm2:1.7b, 7+ Custom Skills)"]
    end

    subgraph Publish["Dual-Engine and Multi-Format Publishing"]
        DUAL["Dual-Engine Compiler multiwriter/ (LaTeX AST -> OMML DOCX + Hardened PDF + Auditors)"]
        PUB["Publishing Exporters multi_writer/export/ (EPUB 3, Fountain PDF, Beamer, Reveal.js, Typst, Quarto)"]
    end

    UI --> Core
    UI --> Editors
    UI --> DataAI
    UI --> Publish
    CLI --> DUAL
    Editors --> Core
    DataAI --> Core
    Publish --> Core
    PWA -. "Standalone Offline Browser Runtime" .-> PWA
```

### Dual-Engine LaTeX PDF ↔ ISO/IEC 29500 Word DOCX Pipeline

```mermaid
flowchart LR
    SRC["Single Source (Overleaf .zip | Modular Dir | .tex)"] --> LOADER["overleaf_project.py (safe_extract_zip, expand_tex_inputs, .aux)"]
    LOADER --> AST["latex_ast.py and bib_resolver.py (Macros, Tables, Figures, Cached Citations)"]
    LOADER --> TEXC["Hardened TeX Compiler (latexmk / pdflatex / tectonic -norc -no-shell-escape --)"]
    AST --> OMML["omml_converter.py and tikz_renderer.py (Native m:oMath + 300-DPI Vector Renders)"]
    OMML --> BUILD["docx_engine/builder.py (ISO/IEC 29500 DOCX, booktabs, Auto-Landscape)"]
    TEXC --> PDF["Overleaf-Identical PDF (or docx-exact / builtin PDF-1.4 fallback)"]
    BUILD --> DOCX["Native Microsoft Word .docx (0 Floating Frames, KeepNext, CantSplit)"]
    DOCX --> OXA["openxml_compliance.py (Schema, Styles, Body Font #38)"]
    PDF --> PAR["pdf_docx_parity.py (Word Ratio, Vocab Recall, Figs/Tabs, 0 Leaks)"]
    DOCX --> PAR
    OXA --> CERT["Certified Dual-Engine JSON Report"]
    PAR --> CERT
```

---

## 2. Complete Repository Package & Module Inventory

### 2.1 `multi_writer/` — Offline Desktop Studio, Knowledge, AI & Data Packages

| Subpackage | Module Path | Primary Responsibilities & Key Symbols |
|---|---|---|
| **Root** | `multi_writer/app.py` | Desktop GUI entrypoint (`multi-writer` console script, `main()`) |
| **AI** | `multi_writer/ai/offline_ai.py` | `LocalAIConfig`, `ManagedOllamaRuntime`, `ProjectContextBuilder`, `OfflineAIEngine`, `SAFE_OFFLINE_MODELS` (`smollm2:1.7b` default) |
| **AI** | `multi_writer/ai/skills.py` | `OfflineAISkill`, `SkillRegistry`, `BUILTIN_SKILLS` (7 hybrid skills), `parse_custom_skill_markdown()`, custom `<project>/ai_skills/*.md` CRUD |
| **Core** | `multi_writer/core/project.py` | `MultiWriterProject`, `BinderItem`, `get_default_user_projects_dir()`, SHA-256 deduplicated Snapshots & 30-version `prune_snapshots()` |
| **Core** | `multi_writer/core/recovery.py` | `atomic_write()`, `atomic_write_bytes()`, `_fsync_directory()`, `CrashRecoveryJournal` (`.recovery_journal.json`) |
| **Core** | `multi_writer/core/security.py` | `SecurityError`, `PathSecurity`, `HTMLSanitizer`, `VaultEncryption` (AES-256-GCM / PBKDF2-HMAC-SHA256), `IntegrityAuditor` |
| **Core** | `multi_writer/core/knowledge_graph.py` | `parse_wikilinks()`, `KnowledgeGraphEngine`, `GraphNode`, `GraphEdge`, `CanvasNode`, `CanvasEdge` (`canvas.json`) |
| **Core** | `multi_writer/core/chronology.py` | `ChronologyEngine` (paradox checker), `TimelineEvent`, `CharacterBirthRecord`, `WritingLogTracker`, `WordFrequencyAnalyzer`, `extended_metadata.json` helpers |
| **Core** | `multi_writer/core/review_comments.py` | `ReviewManager`, `ReviewComment`, `TrackChange` (`review_comments.json`, LaTeX export, OOXML `word/comments.xml`) |
| **Core** | `multi_writer/core/entity_bible.py` | `EntityBible`, `EntityProfile`, `DialogueTracker`, `ManuscriptStructureEngine`, `LocalSystemLanguageManager` |
| **Core** | `multi_writer/core/ywriter_io.py` | `YWriterIO` (hardened `.yw7`/`.yw8` XML round-trip & `generate_continuity_report()`) |
| **Core** | `multi_writer/core/snowflake_wizard.py` | `SnowflakeWizard`, `SnowflakeCharacter`, `SnowflakeScene` (6-step Manuskript wizard + Binder sync) |
| **Core** | `multi_writer/core/chapter_scene_manager.py` | `ChapterSceneManager`, `ChapterFragment`, `SceneFragment` |
| **Core** | `multi_writer/core/rust_accelerator.py` | `HighPerformanceTextIndexer` (pure-Python BM25 inverted index) |
| **Analysis** | `multi_writer/analysis/readability_linter.py` | `ReadabilityStyleLinter`, `StyleHighlight` (8 highlight categories + `style_rules.json`) |
| **Analysis** | `multi_writer/analysis/stats.py`, `grammar.py`, `graphs.py`, `nlp_context.py` | `compute_text_statistics()`, `OfflineGrammarChecker`, `ManuscriptAnalytics`, `LocalEntityTracker` |
| **Editors** | `multi_writer/editors/markdown_editor.py` | `OverleafMarkdownEditor`, `SLASH_COMMANDS` (9 commands), `expand_slash_command()`, `compute_focus_span()` |
| **Editors** | `multi_writer/editors/latex_editor.py` | `parse_tex_project_tree()`, `parse_synctex_mapping()`, `render_pdf_page_image()`, `OfflinePDFCompiler`, `TeXLogInspector`, `LaTeXAutoCompleteEngine`, `LaTeXDiagnosticsEngine`, `LaTeXTemplateLibrary`, `LaTeXLibraryCatalog` |
| **Editors** | `multi_writer/editors/docx_editor.py` | `DocxEditorTab`, `WordPreviewRenderer`, `markdown_to_wysiwyg_html()`, `wysiwyg_html_to_markdown()` |
| **Editors** | `multi_writer/editors/spellcheck.py` | `OfflineSpellChecker` (`dictionary.txt`, memoized Levenshtein), `SpellCheckHighlighter` |
| **Editors** | `multi_writer/editors/diff_viewer.py`, `latex_math.py`, `live_preview.py`, `typewriter_mode.py` | `ManuscriptDiffViewer`, `LaTeXMathRenderer`, `PreviewRenderer`, `TypewriterEditorWidget`, `TypewriterSprintTracker` |
| **Scrivener** | `multi_writer/scrivener/{binder,corkboard,outliner,scrivenings,inspector,characters}.py` | `BinderTreeWidget` (collections, split/merge, trash), `CorkboardView`, `OutlinerView`, `ScriveningsEditor`, `InspectorPanel`, `CharacterDossierTab` |
| **Plottr** | `multi_writer/plottr/{timeline,ui_tab}.py` | `PlotTimelineData`, `PLOTTR_TEMPLATES` (6 templates), `SceneCard`, `Plotline`, `StoryBeatColumn`, `SeriesBible`, `PlottrTimelineTab` |
| **References** | `multi_writer/references/{manager,picker,ui_tab}.py` | `ReferenceManager`, `audit_project_citations()`, `extract_pdf_annotations()`, `fetch_identifier_metadata(allow_network=False)`, `CitationPickerDialog`, `ReferenceLibraryTab` |
| **Export** | `multi_writer/export/docx_export.py` | `DocxEngine` (native `<w:ins>`/`<w:del>`, `word/comments.xml`, `word/footnotes.xml`, ODT, RTF, mail merge) |
| **Export** | `multi_writer/export/epub_fountain.py` | `Epub3Exporter`, `render_book_device_preview_html()`, `FountainParser`, `FountainExporter` (Courier 12 pt PDF-1.4) |
| **Export** | `multi_writer/export/quarto_slides.py` | `execute_code_chunks(allow_execute=False)`, `SlideDeckExporter` (Beamer + offline Reveal.js), `TypstExporter` |
| **Export** | `multi_writer/export/exporter.py` | `ManuscriptExporter` (LaTeX, Overleaf `.zip`, Markdown, HTML) |
| **Data Studio** | `multi_writer/data_studio/__init__.py` | PEP 562 `__getattr__()` / `__dir__()` lazy importer preserving fast cold startup |
| **Data Studio** | `multi_writer/data_studio/dataset.py` | `TabularDataset` (join/pivot/melt/calc/impute/undo-redo), `TabularDataLoader` (CSV/TSV/Excel/SQLite RO/Parquet), `safe_eval_arithmetic()` |
| **Data Studio** | `multi_writer/data_studio/stat_engine.py` | `RLibrary`, `StataEngine`, `ExcelEngine`, `StatisticaEngine`, `StatDistributions`, `BiostatsEngine` + 15 biostatistics functions |
| **Data Studio** | `multi_writer/data_studio/plotter.py`, `plotly_engine.py`, `table_exporter.py` | `TableauPlotterEngine` (10 publication SVG + 600-DPI PNG renderers, Okabe–Ito/Viridis), `PlotlyEngine`, `TableExporter` |
| **Data Studio** | `multi_writer/data_studio/{calc_workbook,dashboard_engine,knime_pipeline,math_prog,asset_shelf,story_analytics,data_viewer_widget}.py` | `CalcWorkbook`, `ReactiveDashboard`, `KnimePipeline` (12 nodes), `MatrixEngine`/`SimplexLPSolver`/`OptimizeEngine`, `ShelfAssetManager`, `StoryAnalyticsExtractor`, `DataStudioWidget` |
| **UI Shell** | `multi_writer/ui/qt_compat.py` | Centralized LGPLv3 `PySide6`-first compatibility & offscreen WebEngine guard |
| **UI Shell** | `multi_writer/ui/{main_window,assistant_pane,compile_dialog,find_replace,project_search,theme}.py` | `MultiWriterApp`, `AntigravityDock`, `LocalContextDock`, `CompileDialog`, `FindReplaceBar`, `ProjectSearchDialog`, `get_theme_tokens()` |

### 2.2 `multiwriter/` — MIT Dual-Engine LaTeX PDF ↔ OpenXML Word Framework

| Module Path | Key Symbols & Role |
|---|---|
| `multiwriter/cli.py` | `main()` implementing `multiwriter build`, `dual`, `audit`, and `parity` |
| `multiwriter/compiler.py` | `discover_tex_engines()`, `compile_overleaf_pdf()`, `compile_overleaf_docx()`, `dual_compile_and_certify()`, `convert_docx_to_pdf_libreoffice()`, `render_docx_to_builtin_pdf()`, `count_latex_log_errors()` |
| `multiwriter/parser/overleaf_project.py` | `OverleafProject`, `load_overleaf_project()`, `safe_extract_zip()`, `expand_tex_inputs()`, `parse_aux_labels()`, `extract_nomenclature()` |
| `multiwriter/parser/latex_ast.py` | `parse_latex_document()`, `extract_document_layout()`, `extract_user_macros()`, `expand_user_macros()`, `parse_latex_table_block_rich()`, `TableBlock`, `TikzBlock` |
| `multiwriter/parser/bib_resolver.py` | `parse_bib_file()`, `lookup_bib_entry()`, `assign_year_disambiguation()`, `clean_latex_accents()`, cached citation & bibliography formatters |
| `multiwriter/parser/math_extractor.py`, `tikz_renderer.py` | `parse_math_to_runs()`, `detect_tikz_blocks()`, `render_tikz_block()` |
| `multiwriter/docx_engine/{builder,omml_converter,page_layout,styles,table_formatter}.py` | `DocxBuilder`, `latex_equation_to_omml_paras()`, `setup_page_geometry()`, `start_landscape_section()`, `setup_document_styles()`, `format_docx_table()` |
| `multiwriter/auditor/{openxml_compliance,pdf_docx_parity}.py` | `audit_openxml_compliance()`, `audit_pdf_docx_parity()` |

### 2.3 Packaging, Tooling, Web PWA & Next-Gen Directories

| Directory / File | Role |
|---|---|
| `scripts/bundle_offline_ollama.py` | Stdlib-only portable Ollama + Apache-2.0 `smollm2:1.7b` CPU-Eco bundle builder |
| `scripts/benchmark_denet.py` | Reusable computational latency & memory profiling harness (`denet` + `resource`/`tracemalloc` fallback) |
| `scripts/generate_icons.py` | Generates cross-platform `icon.png`, `icon.ico`, and macOS `icon.icns` |
| `installer/setup.iss`, `installer_gui.py` | Rootless Inno Setup Windows wizard (`PrivilegesRequired=lowest`) & Python graphical setup/uninstall CLI |
| `build_windows.bat`, `build_macos.sh`, `build_unix.sh` | PyInstaller `--onedir` build scripts linking LGPLv3 `PySide6` dynamically (`--exclude-module PyQt6`) |
| `install.sh`, `install.ps1`, `uninstall.sh`, `uninstall.ps1`, `install_linux_desktop.sh` | Rootless one-line installers (fail-closed `SHA256SUMS.txt`) and clean uninstallers |
| `docs/` | GitHub Pages Web Studio PWA (`docs/index.html`, `docs/sw.js`, `docs/manifest.json`), mirrored installers, `docs/DOCUMENTATION_INDEX.md`, and `docs/guides/*.md` |
| `nextgen/` | Permissive MIT/Apache-2.0 **Tauri v2 + C++20 (`core-cpp/`) + Rust (`src-tauri/`) + TypeScript (`ui/`)** cross-platform stack |

---

## 3. Centralized LGPLv3 `PySide6`-First Compatibility Architecture (`qt_compat.py`)

Every GUI module in `multi_writer/` routes its Qt imports through `multi_writer/ui/qt_compat.py` instead of binding directly to a single Qt wrapper. `detect_qt_binding()` resolves bindings strictly in this order:

1. **`PySide6` (Preferred — LGPLv3):** Official Qt for Python (`PySide6` + `PySide6-Addons`). Dynamically linked via PyInstaller `--onedir` so shared libraries remain user-replaceable under LGPLv3 Section 4(d)(1). Reports `QT_BINDING="PySide6"`, `QT_LICENSE="LGPLv3"`, `is_commercial_safe_binding() == True`.
2. **`PyQt6` (Optional Legacy Developer Fallback — GPLv3):** Available only if a developer manually installs `pip install -e ".[pyqt6]"`. Explicitly excluded from `requirements.txt`, CI, and official PyInstaller releases (`--exclude-module PyQt6`). Reports `is_commercial_safe_binding() == False`.
3. **Headless Mode (`QT_AVAILABLE=False`, `QT_BINDING="headless"`, `QT_LICENSE="none"`):** Exports pure-Python per-instance `_HeadlessSignalDescriptor` / `_headless_slot` stubs so CLI workflows, server scripts, and headless unit tests run cleanly without any Qt binaries installed.

### Offscreen `QtWebEngineView` Crash Protection
Chromium-backed `QWebEngineView` widgets crash under Linux headless QPA (`QT_QPA_PLATFORM=offscreen`, `minimal`, `minimalegl`) or restricted containers. `qt_compat.py` provides two explicit guards checked before every `QWebEngineView` instantiation:
- `is_offscreen_webengine_blocked()` returns `True` when `QT_QPA_PLATFORM` is `offscreen`/`minimal`/`minimalegl` or `MW_DISABLE_WEBENGINE=1`.
- `can_use_webengine()` returns `True` only when `QtWebEngineWidgets` is importable **and** offscreen execution is not active.

Inspect the live binding in any environment:
```bash
python3 -c "from multi_writer.ui.qt_compat import get_qt_binding_info; print(get_qt_binding_info())"
```

---

## 4. Persistence, Security & Performance Invariants

### 4.1 Crash-Safe Atomic Persistence (`multi_writer/core/recovery.py`)
- **`atomic_write()` / `atomic_write_bytes()`:** Writes to a hidden temporary file in the same directory (guaranteeing same-filesystem atomic rename), flushes and calls `os.fsync()` on the file descriptor, preserves existing permissions, replaces the target via `os.replace()`, and calls `_fsync_directory()` on the parent directory FD on POSIX.
- **`CrashRecoveryJournal` (`.recovery_journal.json`):** Records dirty drafts continuously; wipes only on explicit `clear_all(committed=True)`; automatically quarantines corrupted JSON journals to `.recovery_journal.corrupt.<ts>.json` so salvageable text is never overwritten.

### 4.2 Security & Secrets Hygiene (`security.py`, `assistant_pane.py`)
- **`PathSecurity.safe_join()` & `sanitize_filename()`:** Resolves symlinks with `os.path.realpath()` and enforces `os.path.commonpath()` containment; blocks NUL bytes, `..` traversal, cross-drive escapes, and Windows reserved device names (`CON`, `NUL`, `COM1`, etc.).
- **`HTMLSanitizer`:** Strict `HTMLParser` tag/attribute allowlist stripping `<script>`, `<style>`, `<svg>`, `<iframe>`, `on*` handlers, and unsafe URL schemes (`javascript:`, `vbscript:`, `data:`, `file:`, `//`).
- **`VaultEncryption`:** Encrypts `.mwvault` archives with **PBKDF2-HMAC-SHA256 (600,000 iterations) + AES-256-GCM** binding the full 32-byte header as AAD (plus authenticated HMAC-SHA256-CTR fallback), and enforces streaming Zip-Slip, symlink, file-count (`10,000`), single-file (`100 MB`), total-byte (`500 MB`), and compression-ratio (`100x`) limits.
- **OS Keychain Secret Storage:** Optional Cloud API credentials in `multi_writer/ui/assistant_pane.py` use `keyring` (`_KEYRING_SERVICE = "Multi-Writer"`, `_KEYRING_ACCOUNT = "gemini_api_key"`) or volatile session memory — **never** written into `os.environ` or plain project JSON files.

### 4.3 Verified Computational Performance Invariants
Benchmarked against a 389-page doctoral thesis and 50k-row datasets using `denet` and enforced in CI (`tests/test_computational_performance.py`):

| Subsystem | File | Architectural Optimization |
|---|---|---|
| **Cold Startup & Baseline RAM** | `multi_writer/data_studio/__init__.py` | **PEP 562 lazy `__getattr__()`** keeps `TabularDataset`/`TabularDataLoader`/`ColumnMetadata` eager while deferring `PlotlyEngine`, `stat_engine`, `math_prog`, `calc_workbook`, and `knime_pipeline` until requested (saves ~100 MB RSS & >4 s startup) |
| **BibTeX Disambiguation** | `multiwriter/parser/bib_resolver.py` | Precompiled accent regexes + `@functools.lru_cache(maxsize=8192)` on `_clean_latex_accents_cached` / `_clean_author_text_cached` + bounded `_BIB_DB_INDEX_CACHE` reduces `2024a`/`2024b` peer disambiguation from $O(C \cdot B)$ to $O(B)$ once |
| **Full-Thesis Spellcheck** | `multi_writer/editors/spellcheck.py` | Bounded instance-level `_suggest_cache` (8,192 entries, invalidated on `add_word`/`remove_word`), `_words_by_len` length buckets, and `_levenshtein_bounded(..., max_dist=2)` eliminate redundant edits-2 explosions |
| **Large CSV/TSV Type Inference** | `multi_writer/data_studio/dataset.py` | `_infer_column_types()` evaluates at most `_INFER_SAMPLE_MAX = 2000` evenly-spaced non-empty rows per column with fast `float()` checks before precompiled regexes |
| **Local LLM Thread Stability** | `multi_writer/ai/offline_ai.py` | `ManagedOllamaRuntime.build_airgapped_serve_env(..., max_threads=2)` sets `OMP_NUM_THREADS`, `GGML_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, and `OLLAMA_NUM_THREAD` to cap thread counts on low-core CPUs |
| **Pathlib Interop** | `multiwriter/parser/overleaf_project.py` | `load_overleaf_project()` coerces `source_path` via `os.fspath()` so `pathlib.Path` arguments work seamlessly |

---

## 5. Programmatic Python API & CLI Cookbook

### 5.1 Dual-Engine CLI (`multiwriter`)
```bash
# Convert Overleaf .zip or main.tex to native ISO/IEC 29500 Word DOCX
multiwriter build thesis_overleaf.zip -o Thesis.docx --dpi 300

# Compile BOTH PDF & DOCX and certify OpenXML + PDF<->DOCX parity
multiwriter dual thesis_overleaf.zip -o build_out --stem Thesis --pdf-engine auto

# Standalone compliance & parity audits
multiwriter audit build_out/Thesis.docx
multiwriter parity build_out/Thesis.pdf build_out/Thesis.docx
```

### 5.2 Air-Gapped Offline AI & Skill Runner (`OfflineAIEngine`)
```python
from multi_writer.ai.offline_ai import LocalAIConfig, OfflineAIEngine
from multi_writer.core.project import MultiWriterProject

proj = MultiWriterProject("/path/to/My_Thesis")
proj.load()

cfg = LocalAIConfig(model="smollm2:1.7b", max_threads=2, cpu_eco_mode=True, keep_alive="2m")
ai = OfflineAIEngine(cfg)

res = ai.run_skill("data_figures_citations", proj, user_question="Verify Figure 1 and n=505 parity.")
print(res.source, res.data["feedback"])
ai.unload_active_model()
```

### 5.3 Obsidian Knowledge Graph & Visual Canvas (`KnowledgeGraphEngine`)
```python
from multi_writer.core.project import MultiWriterProject
from multi_writer.core.knowledge_graph import KnowledgeGraphEngine, parse_wikilinks

proj = MultiWriterProject("/path/to/My_Project")
proj.load()

kg = KnowledgeGraphEngine(proj)
kg.rebuild()
first_id = next(iter(proj.items))
print("Backlinks:", kg.get_backlinks(first_id))
print("Unlinked mentions:", kg.get_unlinked_mentions(first_id))
html_graph = kg.render_graph_html(dark=True)
kg.populate_canvas_from_graph()
kg.save_canvas()  # Writes atomically to <project>/canvas.json
```

### 5.4 Aeon Chronology & Paradox Detection (`ChronologyEngine`)
```python
from multi_writer.core.chronology import ChronologyEngine, TimelineEvent, CharacterBirthRecord

chrono = ChronologyEngine("/path/to/My_Novel")
chrono.add_birth_record(CharacterBirthRecord(character_name="Elena", birth_date="1992-04-12"))
chrono.add_event(TimelineEvent(
    id="evt_1", title="Lab Discovery", start_date="2024-06-15",
    location="Johannesburg", participants=["Elena"],
))
print("Ages:", chrono.get_event_character_ages("evt_1"))
print("Paradoxes:", chrono.detect_paradoxes())
```

### 5.5 Hemingway / Vale 8-Category Readability Linter (`ReadabilityStyleLinter`)
```python
from multi_writer.analysis.readability_linter import ReadabilityStyleLinter

linter = ReadabilityStyleLinter(project_root="/path/to/My_Thesis", default_spelling="en-GB")
report = linter.analyze_text(
    "The cohort was analyzed quickly in order to optimize CNV detection performance."
)
print("Flesch Reading Ease:", report["stats"]["flesch_reading_ease"])
for h in report["highlights"]:
    print(f"[{h['category']}] {h['text']!r} -> {h['message']}")
```

### 5.6 EPUB 3 Book Publishing (`Epub3Exporter`)
```python
from multi_writer.export.epub_fountain import Epub3Exporter, render_book_device_preview_html

chapters = [
    {"title": "Chapter 1: Foundations", "content": "Opening prose with *emphasis*.\n\n* * *\n\nNext scene."},
    {"title": "Chapter 2: Findings", "content": "Key discoveries and synthesis."},
]
epub_path = Epub3Exporter.export_epub(
    chapters,
    output_path="out/My_Book.epub",
    title="Foundations of Computational Writing",
    author="Author Name",
    style="academic",
    drop_caps=True,
)
preview_html = render_book_device_preview_html(chapters, device="kindle", style="academic")
```

### 5.7 Data Studio Read-Only SQLite, Wrangling & Publication Plots (`TabularDataLoader`)
```python
from multi_writer.data_studio.dataset import TabularDataLoader
from multi_writer.data_studio.stat_engine import mann_whitney_u, adjust_pvalues
from multi_writer.data_studio.plotter import PlotConfig, TableauPlotterEngine

ds = TabularDataLoader.load_sqlite_table("cohort_benchmarks.db", "metrics_summary", limit=5000)
ds.add_calculated_column("f1_pct", "f1_score * 100")

svg = TableauPlotterEngine.render_svg(
    ds,
    PlotConfig(
        chart_type="box_jitter",
        x_col="caller",
        y_col="f1_pct",
        palette="okabe_ito",
        title="Caller F1 Comparison (%)",
        width_mm=160.0,
        height_mm=95.0,
    ),
)
TableauPlotterEngine.save_plot_svg(svg, "figures/caller_f1.svg")
TableauPlotterEngine.export_png_600dpi(svg, "figures/caller_f1_600dpi.png")
```

### 5.8 Computational Profiling Harness (`scripts/benchmark_denet.py`)
```bash
# Quick CI-compatible benchmark printing a Markdown telemetry summary
python3 scripts/benchmark_denet.py --quick --markdown-summary

# Full local profile with JSON export (auto-uses `denet` when installed, else resource/tracemalloc)
python3 scripts/benchmark_denet.py --out-json /tmp/mw_bench.json --markdown-summary
```
