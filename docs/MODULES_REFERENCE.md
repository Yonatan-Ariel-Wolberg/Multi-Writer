# Multi-Writer Modules Reference

**Version:** `1.4.0`
**Scope:** Exhaustive verbatim module-to-codebase mapping for all **32** proprietary Multi-Writer modules plus complete live catalogs for **65** `ScribeMind` skills, **50** `BlueprintShelf` templates, **536 / 506** symbols & **4** SIL OFL Hebrew fonts, **9** `Schematica` SmartArt layouts, **7** `ChromaPlot` physical media, `PaperScope` PDF Toolkit, and **26** Universal Import extensions.
**Related Documents:** [README.md](../README.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [USER_GUIDE.md](USER_GUIDE.md) · [CLI_AND_API_REFERENCE.md](CLI_AND_API_REFERENCE.md)

---

## 1. Master 32-Module Proprietary Mapping

Third-party names appear strictly as file-format compatibility badges (`.docx`, `.tex`, `.scriv`, `.yw7`, `.pptx`, `.xlsx`, `.bib`, `.ris`, `.pdf`, `.doc`/`.dot`, `.odt`, `.ipynb`, `.epub`, `.fountain`).

### 1.1 Core Writing & Publishing (8 Modules)

| Proprietary Module | Format Compatibility | Primary Source Files | Key Classes & Functions |
|---|---|---|---|
| **`VellumMark`** | `.md`, `.markdown`, `.txt` | `multi_writer/editors/markdown_editor.py`, `live_preview.py`, `typewriter_mode.py`, `multi_writer/utils/syntax_highlighter.py`, `multi_writer/core/knowledge_graph.py` | `OverleafMarkdownEditor`, `expand_slash_command`, `PreviewRenderer`, `TypewriterSprintTracker`, `TypewriterEditorWidget`, `KnowledgeGraphEngine` (40 highlight languages) |
| **`CodexPage`** | `.docx`, `.dotx`, `.odt`, `.ott`, `.rtf`, `.doc`, `.dot` | `multi_writer/editors/docx_editor.py`, `paginated_word_canvas.py`, `libreoffice_bridge.py`, `multi_writer/export/docx_export.py`, `odt_export.py`, `multi_writer/core/ole2_reader.py` | `DocxEditorTab`, `WordPreviewRenderer`, `PaginatedWordCanvas`, `DocxEngine`, `OdtExporter`, `Ole2CompoundFile`, `extract_ole2_word_text`, `list_tracked_changes`, `extract_docx_comments` |
| **`TeXAtelier`** | `.tex`, `.ltx`, `.zip`, `.pdf`, `.docx` | `multi_writer/editors/latex_editor.py`, `latex_math.py`, `multiwriter/compiler.py`, `multiwriter/tex_cache_manager.py`, `multiwriter/parser/{overleaf_project,latex_ast,math_extractor,bib_resolver,tikz_renderer}.py`, `multiwriter/docx_engine/{builder,omml_converter,page_layout,styles,svg_vector,table_formatter}.py`, `multiwriter/auditor/{openxml_compliance,pdf_docx_parity}.py` | `LaTeXDiagnosticsEngine`, `OfflinePDFCompiler`, `LaTeXPreambleManager`, `TableCorrectionEngine`, `DocxBuilder`, `build_display_equation_omml_plan`, `latex_equation_to_omml_paras`, `omml_eqarr_rows_to_latex`, `omml_to_latex`, `TexCacheManager`, `compile_overleaf_docx`, `dual_compile_and_certify`, `audit_openxml_compliance`, `audit_pdf_docx_parity` |
| **`BookSpine`** | `.scriv`, `.md`, `.txt` | `multi_writer/scrivener/{binder,corkboard,outliner,inspector,scrivenings}.py`, `multi_writer/core/{project,chapter_scene_manager,scrivener_io}.py`, `multi_writer/ui/compile_dialog.py` | `BinderTreeWidget`, `CorkboardView`, `OutlinerView`, `InspectorPanel`, `ScriveningsEngine`, `MultiWriterProject`, `ScrivenerImporter`, `ScrivenerExporter`, `CompileDialog`, `compile_project` |
| **`PodiumStage`** | `.pptx`, `.potx`, Beamer `.tex`, HTML | `multi_writer/ui/slide_studio_tab.py`, `multi_writer/export/pptx_export.py`, `multi_writer/export/quarto_slides.py` | `SlideDeckStudioTab`, `SlideItem`, `PptxExporter`, `Slide`, `SlideDeckExporter` |
| **`Bookwright`** | `.epub`, `.pdf`, `.typ` | `multi_writer/export/epub_fountain.py`, `pdfa_preflight.py`, `quarto_slides.py`, `exporter.py`, `multi_writer/core/native_pdf_fallback.py` | `Epub3Exporter`, `render_book_device_preview_html`, `convert_to_pdfa2b`, `calculate_paperback_cover_specs`, `run_pdf_visual_preflight`, `TypstExporter`, `markdown_to_native_pdf_bytes`, `write_native_pdf` |
| **`CueSheet`** | `.fountain` | `multi_writer/export/epub_fountain.py` | `FountainElement`, `FountainDocument`, `FountainParser`, `FountainExporter` |
| **`BlueprintShelf`** | `.md`, `.tex`, `.docx`, `.csv`, `.json` | `multi_writer/core/template_library.py`, `multi_writer/ui/template_gallery_dialog.py`, `multi_writer/editors/docx_editor.py`, `multi_writer/export/docx_export.py` | `TemplateLibrary` (**50** templates), `TableTemplateGallery` (**7**), `FigureTemplateGallery` (**7**), `TemplateGalleryDialog`, `MailMergeDialog`, `render_mail_merge` |

### 1.2 Long-Form Narrative & Fiction (4 Modules)

| Proprietary Module | Format Compatibility | Primary Source Files | Key Classes & Functions |
|---|---|---|---|
| **`ThreadLine`** | `.json`, `.md` | `multi_writer/plottr/{timeline,ui_tab}.py`, `multi_writer/core/chronology.py` | `PlotTimelineData`, `Plotline`, `StoryBeatColumn`, `SceneCard`, `SeriesBible`, `PlottrTimelineTab`, `ChronologyEngine`, `TimelineEvent` (6 built-in structural templates) |
| **`SeedOutline`** | `.json`, `.md` | `multi_writer/core/snowflake_wizard.py`, `multi_writer/ui/studio_dialogs.py` | `SnowflakeWizard`, `SnowflakeCharacter`, `SnowflakeScene`, `SnowflakeWizardDialog` |
| **`PersonaIndex`** | `.yw7`, `.json` | `multi_writer/core/{entity_bible,ywriter_io}.py`, `multi_writer/scrivener/characters.py`, `multi_writer/analysis/nlp_context.py` | `EntityBible`, `EntityProfile`, `DialogueTracker`, `YWriterIO`, `CharacterDossierTab`, `LocalEntityTracker` |
| **`CadenceMeter`** | `.md`, `.tex`, `.docx` | `multi_writer/analysis/{graphs,stats}.py`, `multi_writer/data_studio/story_analytics.py`, `multi_writer/core/chronology.py` | `ManuscriptAnalytics`, `compute_text_statistics`, `StoryAnalyticsExtractor`, `WritingLogTracker`, `WordFrequencyAnalyzer`, `DeadlineSchedulerDialog` |

### 1.3 Data, Computation & Publication Visuals (9 Modules)

| Proprietary Module | Format Compatibility | Primary Source Files | Key Classes & Functions |
|---|---|---|---|
| **`CellMatrix`** | `.xlsx`, `.csv`, `.tsv` | `multi_writer/data_studio/{calc_workbook,dataset,xlsx_export,data_viewer_widget}.py` | `CalcWorkbook`, `CalcSheet`, `CalcCell`, `SpillArray`, `TabularDataset`, `TabularDataLoader`, `safe_eval_arithmetic`, `XlsxExporter`, `DataStudioWidget` |
| **`KernelPad`** | `.ipynb`, `.py`, `.R` | `multi_writer/data_studio/{notebook_kernel,notebook_tab}.py`, `multi_writer/export/quarto_slides.py` | `NotebookDocument`, `NotebookCell`, `PersistentPythonKernel`, `PersistentRKernel`, `NotebookDebugger`, `ReactiveWidgetRegistry`, `mw_slider`, `mw_dropdown`, `mw_checkbox`, `NotebookStudioTab`, `execute_code_chunks` |
| **`StrataSQL`** | `.sqlite`, `.db`, `.parquet` | `multi_writer/data_studio/sql_studio.py` | `OfflineSqlEngine`, `SqlStudioPanel`, `attach_parquet_duckdb` |
| **`NodeStream`** | `.csv`, `.tsv`, `.xlsx`, `.json` | `multi_writer/data_studio/knime_pipeline.py` | `KnimePipeline`, `PipelineNode`, `CSVReaderNode`, `RowFilterNode`, `ColumnFilterNode`, `MathFormulaNode`, `NormalizerNode`, `GroupByAggregatorNode`, `safe_eval_row_expression` |
| **`InferLab`** | `.csv`, `.tsv`, `.xlsx`, `.sqlite` | `multi_writer/data_studio/{stat_engine,math_prog}.py` | `StatDistributions`, `BiostatsEngine`, `RLibrary`, `StataEngine`, `ExcelEngine`, `StatisticaEngine`, `mann_whitney_u`, `wilcoxon_signed_rank`, `kruskal_wallis`, `fisher_exact_2x2`, `clopper_pearson_ci`, `adjust_pvalues`, `logistic_regression_irls`, `poisson_regression_irls`, `MatrixEngine`, `SimplexLPSolver`, `OptimizeEngine` |
| **`ChromaPlot`** | `.svg`, `.pdf`, `.png`, `.jpg` | `multi_writer/data_studio/{publication_plotter,vector_scale_presets,plotter,svg_annotator,asset_shelf}.py` | `PublicationPlotterEngine`, `PublicationPlotConfig`, `PanelSpec`, `PHYSICAL_MEDIUM_PRESETS` (**7** media Card → A0), `scale_svg_for_medium`, `audit_svg_optical_legibility`, `check_effective_raster_dpi`, `TableauPlotterEngine`, `SvgAnnotationCanvas`, `SvgAnnotatorWidget`, `ShelfAssetManager` |
| **`Schematica`** | `.svg`, `.png`, `.mmd` | `multi_writer/export/{flowsketch_smartart,mermaid_renderer}.py`, `multi_writer/data_studio/smart_diagrams.py` | `SMARTART_LAYOUT_SPECS` (**9** layouts), `SMARTART_PALETTES` (**4** palettes), `parse_smartart_outline`, `render_smartart_svg`, `SmartDiagramEngine` (**7** families), `MermaidRenderer` |
| **`Tabularium`** | `.tex`, `.docx`, `.md`, `.csv` | `multi_writer/data_studio/table_exporter.py`, `multi_writer/ui/table_builder_dialog.py`, `multiwriter/docx_engine/table_formatter.py` | `TableExporter`, `TableFormatSpec`, `ComplexTableModel`, `ComplexTableBuilderDialog`, `format_docx_table` |
| **`ScoreGlass`** | `.html`, `.svg`, `.json` | `multi_writer/data_studio/{dashboard_engine,plotly_engine}.py` | `ReactiveDashboard`, `KpiCard`, `ControlSlice`, `PlotlyEngine` |

### 1.4 Research, Language & Offline AI (4 Modules)

| Proprietary Module | Format Compatibility | Primary Source Files | Key Classes & Functions |
|---|---|---|---|
| **`BiblioDesk`** | `.bib`, `.ris`, `.sqlite`, `.json` | `multi_writer/references/{manager,csl_engine,picker,ui_tab}.py` | `ReferenceManager`, `ReferenceItem`, `CollectionNode`, `clean_mendeley_bibtex`, `audit_project_citations`, `OfflineCslEngine` (6 built-in styles), `CitationPickerDialog`, `ReferenceLibraryTab` |
| **`PaperScope`** | `.pdf`, `.json`, `.md` | `multi_writer/references/{pdf_toolkit,pdf_reader}.py` | `merge_pdfs`, `split_pdf`, `split_pdf_into_chunks`, `parse_page_spec`, `reorder_delete_rotate_pages`, `add_pdf_annotations`, `extract_pdf_annotations`, `annotations_to_citevault_highlights`, `stamp_pdf`, `get_pdf_metadata`, `edit_pdf_metadata`, `scrub_pdf_metadata`, `LocalPdfDocument`, `LocalPdfReaderWidget` |
| **`Orthograph`** | `.md`, `.tex`, `.docx`, `.txt` | `multi_writer/editors/spellcheck.py`, `multi_writer/analysis/{grammar,grammar_engine,readability_linter,terminology_auditor,writing_quality}.py` | `OfflineSpellChecker`, `OfflineTtsReader`, `OfflineGrammarEngine`, `ReadabilityStyleLinter`, `audit_project_terminology`, `WritingQualityEngine` |
| **`ScribeMind`** | All project formats + `ai_skills/*.md` | `multi_writer/ai/{offline_ai,skills}.py`, `multi_writer/ui/assistant_pane.py`, `multi_writer/core/offline_dictation.py` | `OfflineAIEngine`, `TurboEcoConfig`, `compute_turbo_eco_profile`, `get_turbo_eco_ollama_env`, `ManagedOllamaRuntime`, `OpenAICompatLoopbackClient`, `OllamaClient`, `ProjectContextBuilder`, `BUILTIN_SKILLS` (**65**), `SKILL_SUITES` (**11**), `route_relevant_skills`, `run_auto_routed_skills`, `ManuscriptInteraction`, `ManuscriptEditAction`, `SkillRegistry`, `OfflineDictationEngine` |

### 1.5 Security, Sync, Versioning & Operations (7 Modules)

| Proprietary Module | Format Compatibility | Primary Source Files | Key Classes & Functions |
|---|---|---|---|
| **`FileCompass`** | **26** routed file extensions | `multi_writer/ui/project_file_explorer.py`, `multi_writer/core/universal_import.py`, `multi_writer/ui/{project_search,document_outline,command_palette}.py` | `ProjectFileExplorerWidget`, `ProjectFileExplorerDock`, `route_for_extension`, `resolve_safe_path`, `scan_project_tree`, `import_any_input`, `detect_input_format`, `search_project` |
| **`MirrorLink`** | `.mwreview`, `.md`, `.docx`, `.tex` | `multi_writer/ui/document_sync_mixin.py`, `multi_writer/core/{collab_merge,lan_sync,review_comments}.py` | `DocumentSyncMixin`, `three_way_merge_markdown`, `export_review_bundle`, `verify_review_bundle`, `import_and_merge_review_bundle`, `LanSyncServer`, `LanSyncClient`, `ReviewManager` |
| **`DeltaTrace`** | `.git`, `.md`, `.tex`, `.docx` | `multi_writer/editors/diff_viewer.py`, `multi_writer/ui/git_collab_panel.py` | `ManuscriptDiffViewer`, `LocalGitService`, `GitCollabPanel`, `render_diff_html` |
| **`KeystoneLock`** | `.mwvault`, `.mw_access.gate.json` | `multi_writer/core/vault_privacy.py`, `web_studio/src/wave_n_wizards_security.js` | `ProjectVault`, `ProjectPasswordGate`, `hkdf_extract`, `hkdf_expand`, `hkdf_sha256`, `derive_domain_subkeys` |
| **`AnchorWAL`** | `.mw_journal.wal.json`, `.zip` | `multi_writer/core/{recovery,project_backup,project_health}.py` | `WalProjectTransaction`, `CrashRecoveryJournal`, `atomic_write`, `atomic_write_bytes`, `recover_project_wal`, `sweep_orphaned_temp_files`, `create_project_backup`, `verify_project_backup`, `restore_project_backup`, `run_project_health_check` |
| **`SentinelScan`** | All project & export files | `multi_writer/core/{security,vault_privacy,plugin_sdk,commercial_ops}.py` | `StrictAirGapPolicy`, `HTMLSanitizer`, `PathSecurity`, `PrivacyPreflightScanner`, `scan_phishing_and_scam_links`, `PluginManager`, `OfflineLicenseVerifier`, `export_sanitized_diagnostics_zip` |
| **`HealthBeacon`** | CLI, GUI Wizards, `.sh`, `.ps1` | `multi_writer/core/{doctor,file_associations,i18n,logging_utils}.py`, `installer_gui.py`, `uninstaller_gui.py`, `install.sh`, `install.ps1`, `uninstall.sh`, `uninstall.ps1` | `MultiWriterDoctor`, `ERROR_CATALOG` (`MW-E001`–`MW-E020`), `enforce_rootless_unprivileged`, `build_optional_runtime_guide`, `OPTIONAL_RUNTIMES` |

---

## 2. `ScribeMind` Complete Catalog — 65 Auto-Routed Skills Across 11 Suites (A–K)

Defined in `multi_writer/ai/skills.py` (`BUILTIN_SKILLS`: **65** skills, `SKILL_SUITES`: **11** suites, `SKILL_ALIASES`: **85** aliases, `_DOC_CONTEXT_DETECTORS`: **17** detectors). Every built-in skill includes a deterministic pure-Python `precheck_fn` that works even in Zero-LLM mode, plus unlimited custom `<project>/ai_skills/*.md` skills.

| Suite | Title | Count | Verbatim Skill IDs |
|---|---|---:|---|
| **A** | App Mastery, Onboarding & Troubleshooting | **6** | `workspace_onboarding_coach`, `cross_editor_format_troubleshooter`, `import_migration_repair_advisor`, `project_health_safety_advisor`, `template_and_style_selector`, `offline_runtime_and_ram_tuner` |
| **B** | Manuscript Architecture, Outlining & Coherence | **6** | `research_question_hypothesis_spine`, `chapter_outline_architect`, `cross_chapter_continuity`, `section_altitude_and_redundancy_guard`, `acronym_and_nomenclature_auditor`, `executive_summarizer` |
| **C** | Academic Prose, Clarity, Style & Humanization | **6** | `academic_rigor_style`, `anti_slop_de_ai_humanizer`, `conciseness_bloat_trimmer`, `dialect_and_grammar_consistency_auditor`, `readability_and_cognitive_load_coach`, `tone_and_audience_calibrator` |
| **D** | Mathematical, Statistical & Empirical Integrity | **6** | `data_figures_citations`, `results_table_narrator`, `statistical_rigour_and_fallacy_hunter`, `equation_notation_and_symbol_auditor`, `methods_reproducibility_auditor`, `table_and_figure_caption_splitter` |
| **E** | Data Science, Spreadsheets, SQL & Visualisation Copilots | **5** | `sql_calc_notebook_copilot`, `gridcalc_formula_and_budget_copilot`, `labbench_notebook_and_code_copilot`, `dataloom_etl_recipe_advisor`, `vectorplot_and_flowsketch_designer` |
| **F** | Literature, Citations & Knowledge Management | **5** | `latex_biblatex_auditor`, `citation_highlight_entailment`, `literature_gap_and_synthesis_mapper`, `nexusgraph_knowledge_linker`, `memodeck_study_card_generator` |
| **G** | LaTeX, OOXML, Print & Typesetting QA | **4** | `typeset_latex_log_troubleshooter`, `folio_docx_and_print_layout_auditor`, `booktabs_and_table_clarity_refiner`, `pressforge_epub_and_print_preflight` |
| **H** | Peer Review, Viva Defence & Publication Strategy | **5** | `peer_reviewer_viva_interrogator`, `viva_voce_oral_defence_coach`, `reviewer_rebuttal_drafter`, `journal_submission_and_reporting_gate`, `slides_abstract_distiller` |
| **I** | Privacy, Governance & Collaboration Safety | **3** | `privacy_phi_popia_deid_reviewer`, `ethics_consent_and_ai_governance_auditor`, `three_way_merge_and_review_mediator` |
| **J** | Fiction, Screenplay & Narrative Craft | **14** | `creative_scene_craft`, `fiction_continuity_pacing`, `scenescript_screenplay_formatter_coach`, `world_bible_and_character_consistency_guard`, `dialogue_subtext_and_voice_distinctor`, `show_dont_tell_and_sensory_immersion`, `pov_and_psychic_distance_guard`, `plot_hole_and_chekhov_tracker`, `character_arc_and_motivation_auditor`, `opening_hook_and_chapter_cliffhanger_coach`, `emotional_beat_and_tension_curve_mapper`, `info_dump_and_exposition_integrator`, `genre_tropes_and_reader_promise_auditor`, `blurb_query_and_synopsis_pitcher` |
| **K** | Domain-Specialist Document-Type Coaches | **5** | `technical_docs_sop_and_rfc_auditor`, `grant_proposal_and_specific_aims_coach`, `nonfiction_book_and_policy_brief_coach`, `career_cv_and_executive_comms_coach`, `stageplay_poetry_and_prose_rhythm_coach` |

### Custom Per-Project Skills (`<project>/ai_skills/*.md`)
Drop Markdown files into `<project>/ai_skills/` with key-value frontmatter parsed by `parse_custom_skill_markdown`:
```markdown
---
name: Journal Specific Aims Gate
description: Verify specific aims stay independent and quantified
scope: chapter
temperature: 0.2
modules: binder, references, data_studio
---
Audit the supplied section for aim interdependence, missing sample sizes, and unquantified impact claims.
```

### `ScribeMind` 16 GB RAM Turbo-Eco Profiles & Safe Model Tiers
- **Model Tiers (`OFFLINE_MODEL_TIERS`):**
  - `eco` *(default, <= 2 GB RAM, min 4 GB host)*: `smollm2:1.7b` (HuggingFace, Apache-2.0, `num_ctx=4096`)
  - `balanced_16gb` *(<= 3.5 GB RAM, min 10 GB host)*: `phi4-mini` (Microsoft, MIT, `num_ctx=8192`)
  - `deep_16gb` *(~5.0 GB RAM, min 14 GB host)*: `mistral:7b-instruct` (Mistral AI, Apache-2.0, `num_ctx=8192`)
  - `workstation_32gb` *(~8.0 GB RAM, hard-blocked < 24 GB host)*: `mistral-nemo:12b` (Mistral/NVIDIA, Apache-2.0, `num_ctx=16384`)
- **Additional Bundled Safe Models (`SAFE_OFFLINE_MODELS`):** `smollm2:360m` (270 MB disk, ~500 MB RAM, Apache-2.0), `granite3.1-dense:2b` (IBM, ~1.9 GB RAM, Apache-2.0).
- **16 GB Turbo-Eco Parameters (`compute_turbo_eco_profile`):** `kv_cache_type="q8_0"`, `keep_alive="3m"`, `flash_attention=1`, `max_loaded_models=1`, `num_parallel=1`, `num_thread=6`, `temperature=0.2` (clamped `0.15..0.25`); context scaling: `selection`/`paragraph` (`4,096`/`512`), `chapter`/`whole_thesis` (`8,192`/`768`), `multi_chapter` (`16,384`/`1,024`).

---

## 3. `BlueprintShelf` Complete Catalog — 50 Built-In Document Templates

Defined in `multi_writer/core/template_library.py` (`TemplateLibrary`). Every template ships with synchronized Markdown (`VellumMark`), compilable LaTeX (`TeXAtelier`), `BookSpine` folder structure, and `CodexPage` Word style profile.

### 3.1 Journals & Academic (18 Templates)
1. `academic_article` — Standard Academic Article
2. `ieee_transactions` — IEEE Transactions / Conference
3. `acm_conference` — ACM Conference Proceedings (SIGCONF)
4. `nature_springer` — Nature / Springer Scientific Article
5. `springer_lncs` — Springer LNCS (Lecture Notes in Computer Science)
6. `journal_apa7` — APA 7th Edition Manuscript
7. `journal_elsevier` — Elsevier Journal Article (`elsarticle`)
8. `journal_plos` — PLOS ONE / PLOS Biology Article
9. `journal_oxford_bioinformatics` — Oxford Bioinformatics (Original Paper / Application Note)
10. `journal_cell_ajhg` — Cell Press / AJHG (Human Genetics)
11. `journal_neurips_icml` — NeurIPS / ICML Machine Learning Paper
12. `beamer_presentation` — Academic Presentation (Beamer Slides)
13. `phd_dissertation` — PhD / Doctoral Dissertation
14. `literature_review` — Systematic / Scoping Literature Review
15. `peer_review_rebuttal` — Peer-Review Rebuttal & Schedule of Corrections
16. `conference_poster_a0` — ISO A0 Scientific Conference Poster
17. `lab_report` — Experimental Laboratory Report
18. `ethics_protocol` — Human Research Ethics Protocol

### 3.2 Technical Writing & Manuals (7 Templates)
19. `tech_user_manual` — Software User Manual & Admin Guide
20. `tech_sop` — Standard Operating Procedure (SOP)
21. `tech_api_reference` — API / SDK Technical Reference Manual
22. `tech_rfc_adr` — Architecture RFC & Decision Record (ADR)
23. `tech_whitepaper` — Engineering & Technical Whitepaper
24. `security_audit_report` — Application Security & Privacy Audit Report
25. `release_notes` — Software Release Notes & Changelog

### 3.3 Fiction & Screenwriting (9 Templates)
26. `fiction_novel` — Novel Manuscript (Chapters & Scenes)
27. `fiction_short_story` — Literary Short Story Manuscript
28. `fiction_novella` — Novella Manuscript
29. `fiction_screenplay` — Feature Screenplay (Fountain Format)
30. `fiction_stageplay` — Two-Act Stageplay Script
31. `story_bible` — Fiction World & Series Story Bible
32. `character_dossier` — Character Profile & Arc Dossier
33. `chapter_outline` — Structured Book / Novel Chapter Outline
34. `poetry_anthology` — Poetry & Literary Anthology Collection

### 3.4 Non-Fiction & Books (7 Templates)
35. `nonfiction_book` — Non-Fiction Trade / Academic Book
36. `nonfiction_memoir` — Memoir & Biography Manuscript
37. `nonfiction_case_study` — Empirical Case Study Report
38. `nonfiction_grant_proposal` — Research Grant Proposal (Specific Aims & Budget)
39. `nonfiction_policy_brief` — Evidence-Based Policy Brief
40. `grant_budget_tco` — Academic Grant Budget & Institutional TCO Analysis
41. `ebook_frontmatter` — E-Book & Print Frontmatter / Copyright Pack

### 3.5 Professional & Correspondence (9 Templates)
42. `prof_academic_cv` — Academic Curriculum Vitae (CV)
43. `prof_industry_resume` — Industry Technical / Executive Résumé
44. `prof_cover_letter` — Professional Cover Letter
45. `prof_motivation_letter` — Letter of Motivation / Statement of Purpose
46. `prof_open_letter` — Open Letter / Public Press Release
47. `prof_newsletter` — Institutional / Research Newsletter
48. `prof_meeting_memo` — Executive Memorandum & Meeting Minutes
49. `invoice_billing` — Commercial / Research Invoice
50. `reference_letter` — Academic / Professional Reference Letter

### 3.6 Complementary `TableTemplateGallery` (7) & `FigureTemplateGallery` (7)
- **Table Templates (`TableTemplateGallery`):** `booktabs_results`, `threeparttable_notes`, `longtable_multipage`, `tabularx_fullwidth`, `sidewaystable_landscape`, `clinical_table1`, `comparison_matrix`.
- **Figure Templates (`FigureTemplateGallery`):** `single_figure`, `subfigures_1x2`, `subfigures_1x3`, `subfigures_2x2`, `figure_star_twocol`, `wrapfigure_inset`, `sidewaysfigure_landscape`.

---

## 4. Symbol Catalog (536 Python / 506 Web Studio Across 15 Categories) & Hebrew SIL OFL Fonts

### 4.1 15 Symbol Categories

| # | Python Category (`typography_symbols.py`) | Python Count | Web Studio Category (`wave_k_catalogs.js`) | Web Studio Count |
|---:|---|---:|---|---:|
| 1 | Greek Lowercase | 32 | Greek Lowercase | 31 |
| 2 | Greek Uppercase | 26 | Greek Uppercase | 25 |
| 3 | Math Operators | 36 | Arithmetic & Algebra | 34 |
| 4 | Relations & Inequalities | 38 | Relations & Comparisons | 36 |
| 5 | Sets & Logic | 38 | Set Theory & Logic | 34 |
| 6 | Calculus & Linear Algebra | 30 | Calculus & Analysis | 32 |
| 7 | Arrows | 39 | Arrows & Mappings | 34 |
| 8 | Accents & Diacritics | 26 | Geometry & Number Sets | 32 |
| 9 | Brackets & Delimiters | 24 | Statistics & Probability | 28 |
| 10 | Science, Genomics & SI Units | 26 | Physics, Chemistry & Units | 32 |
| 11 | Typographic & Legal | 34 | Typography & Editorial | 32 |
| 12 | Currency, Super/Subscripts & Fractions | 64 | Currency, Badges & Technical | 33 |
| 13 | **Hebrew Letters & Punctuation** | **32** | **Hebrew Letters & Punctuation** | **32** |
| 14 | **Hebrew Vowelisation (Niqqud & Vocalised)** | **64** | **Hebrew Vowelisation (Niqqud & Vocalised)** | **64** |
| 15 | **Hebrew Rashi Script (27 Letters)** | **27** | **Hebrew Rashi Script (27 Letters)** | **27** |
| | **Total** | **536** | **Total** | **506** |

### 4.2 SIL OFL 1.1 Font Catalog (31 Python / 30 Web Studio) & 4 Dedicated Hebrew Fonts

| Hebrew Font Family | License | Metric / Script Role | LaTeX Package | CSS / Preview Stack |
|---|---|---|---|---|
| **`Noto Rashi Hebrew`** | SIL OFL 1.1 | Rashi / Guttman Rashi commentary script | `fontspec` | `'Noto Rashi Hebrew', 'Rashi', 'Guttman Rashi', 'Frank Ruhl Libre', serif` |
| **`Noto Serif Hebrew`** | SIL OFL 1.1 | Classical Hebrew serif (`David` / `FrankRuehl`) | `fontspec` | `'Noto Serif Hebrew', 'Frank Ruhl Libre', 'Ezra SIL', serif` |
| **`Frank Ruhl Libre`** | SIL OFL 1.1 | Editorial Hebrew serif | `fontspec` | `'Frank Ruhl Libre', 'Noto Serif Hebrew', 'Ezra SIL', serif` |
| **`Ezra SIL`** | SIL OFL 1.1 | Biblical / scholarly Niqqud serif (`SBL Hebrew`) | `fontspec` | `'Ezra SIL', 'Noto Serif Hebrew', 'Frank Ruhl Libre', serif` |

Helpers `format_rashi_html_span` and `format_rashi_docx_run_xml` wrap Rashi script characters cleanly for HTML preview and native OOXML `.docx` runs.

---

## 5. `Schematica` — 9 Native Geometric SmartArt Layouts & Diagrams

Defined in `multi_writer/export/flowsketch_smartart.py` (`SMARTART_LAYOUT_SPECS`, **4** palettes: `okabe_ito`, `viridis`, `academic_navy`, `monochrome`):

| # | Layout ID | Display Name | Category | Description |
|---:|---|---|---|---|
| 1 | `chevron_process` | Chevron Process | `process` | Interlocking chevron arrows with numbered badges for linear multi-stage workflows |
| 2 | `circular_cycle` | Circular Cycle | `cycle` | Circular ring of nodes linked by curved SVG arc arrows for iterative feedback loops |
| 3 | `pyramid` | Proportional Pyramid | `hierarchy` | Stacked proportional triangle and trapezoid tiers for hierarchical taxonomies |
| 4 | `inverted_funnel` | Inverted Attrition Funnel | `funnel` | Discovery/attrition funnel with proportional trapezoid tiers, counts, and retention flow |
| 5 | `venn_diagram` | Venn Diagram (2-Set & 3-Set) | `relationship` | Overlapping translucent 2-set or 3-set Venn circles with explicit intersection labels |
| 6 | `matrix_2x2` | 2×2 Quadrant / SWOT Matrix | `matrix` | Styled 2×2 grid with colored corner accents, quadrant badges, and axis labels |
| 7 | `radial_hub` | Radial Hub & Spokes | `relationship` | Central hub circle with evenly distributed radial spoke nodes and connecting lines |
| 8 | `concentric_target` | Concentric Target Rings | `hierarchy` | Concentric bull's-eye target rings with collision-free horizontal leader callouts |
| 9 | `pillar_cards` | Pillar Accent Cards | `list` | Vertical accent-bar SmartArt pillar cards with vector badges, headers, and bullet points |

Complemented by `SmartDiagramEngine` (`multi_writer/data_studio/smart_diagrams.py`, **7** families: `process_chevron`, `cycle`, `hierarchy`, `pyramid`, `venn`, `matrix_2x2`, `timeline`) and offline `MermaidRenderer` (`multi_writer/export/mermaid_renderer.py`).

---

## 6. `ChromaPlot` — 7 Physical Medium Presets (Business Card → ISO A0 Poster)

Defined in `multi_writer/data_studio/vector_scale_presets.py` (`PHYSICAL_MEDIUM_PRESETS`, **22** canonical aliases in `MEDIUM_PRESET_ALIASES`):

| Medium ID | Aliases | Dimensions (mm) | Bleed | Body / Title Min (pt) | Stroke Min (pt) | Target / Min DPI | View Dist (m) |
|---|---|---:|---:|---:|---:|---:|---:|
| `business_card` | `card`, `business-card` | `85 × 55` | `3.0 mm` | `6.5 / 8.5` | `0.50` | `600 / 300` | `0.30` |
| `journal_single_col` | `single_col`, `journal_1col`, `nature_single` | `89 × 68` | `0.0 mm` | `7.0 / 9.0` | `0.50` | `600 / 300` | `0.35` |
| `journal_double_col` | `double_col`, `journal_2col`, `nature_double` | `183 × 120` | `0.0 mm` | `7.5 / 10.0` | `0.60` | `600 / 300` | `0.35` |
| `a4_thesis` | `a4`, `thesis`, `a4_plate` | `160 × 110` *(on `210 × 297`)* | `0.0 mm` | `8.0 / 11.0` | `0.75` | `600 / 300` | `0.40` |
| `slide_16x9` | `slide`, `slides`, `16x9`, `beamer_16x9`, `pptx_16x9` | `338.67 × 190.5` | `0.0 mm` | `14.0 / 24.0` | `1.25` | `300 / 150` | `2.50` |
| `iso_a1_poster` | `a1`, `a1_poster`, `poster_a1` | `594 × 841` | `3.0 mm` | `20.0 / 56.0` | `1.50` | `300 / 150` | `1.20` |
| `iso_a0_poster` | `a0`, `a0_poster`, `poster_a0` | `841 × 1,189` | `3.0 mm` | `24.0 / 72.0` | `2.00` | `300 / 150` | `1.50` |

---

## 7. `PaperScope` PDF Toolkit & Universal Import Extensions

### 7.1 `PaperScope` Pure-Python PDF Toolkit (`multi_writer/references/pdf_toolkit.py`)
Zero GPL/AGPL libraries (`MIT`, pure Python stdlib; optional BSD-3 `pypdf` cross-check; `<= 100 MiB` cap; fail-closed `PdfEncryptionError` on encrypted PDFs):
- **Structure & Assembly:** `merge_pdfs`, `split_pdf`, `split_pdf_into_chunks`, `parse_page_spec`, `reorder_delete_rotate_pages` (`0`/`90`/`180`/`270` absolute or `relative_rotation=True`).
- **Annotations & `BiblioDesk` Sync:** `add_pdf_annotations` (`/Text` sticky notes & `/Highlight` quads), `extract_pdf_annotations`, `export_annotations_json`, `export_annotations_markdown`, `annotations_to_citevault_highlights`.
- **Stamping & Privacy:** `stamp_pdf` (semi-transparent diagonal `/ExtGState` watermark, running header/footer, `"Page {page} of {total}"`), `get_pdf_metadata`, `edit_pdf_metadata`, `scrub_pdf_metadata` (rebuilds live object graph removing `/Info`, XMP `/Metadata`, `/PieceInfo`, and personal authoring strings).
- **Atomic File Wrappers:** `merge_pdf_files`, `split_pdf_file`, `split_pdf_file_into_chunks`, `reorder_delete_rotate_pdf_file`, `annotate_pdf_file`, `extract_pdf_annotations_from_file`, `export_pdf_annotations_file`, `stamp_pdf_file`, `edit_pdf_metadata_file`, `scrub_pdf_file`.

### 7.2 Universal Import — 26 Supported Extensions (`multi_writer/core/universal_import.py`)
`.md`, `.markdown`, `.txt`, `.tex`, `.ltx`, `.zip`, `.docx`, `.dotx`, `.dot`, `.doc` *(pure-Python OLE2)*, `.odt`, `.ott`, `.scriv`, `.pptx`, `.potx`, `.xlsx`, `.csv`, `.tsv`, `.epub`, `.pdf`, `.html`, `.htm`, `.rtf`, `.ipynb`, `.bib`, `.ris`.
